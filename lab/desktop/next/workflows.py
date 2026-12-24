"""Offline report for the three five-client workflows. Replays use recorded events only."""

from html import escape as h

from .report import ROOT, details, read, section, tabs

CLIENTS = {
    "electron": "Electron",
    "gpui": "GPUI",
    "gtk": "GTK 4",
    "qt": "Qt Quick",
    "rune": "Rune",
}
CHAPTERS = {
    "inspect": "Inspect & ask",
    "mixed": "Focus & recovery",
    "remote": "Remote & Bay",
    "decisions": "Design implications",
    "reproduce": "Reproduce",
}
TRACES = {
    "inspect": (
        40,
        ["Current selection", "Pinned reference", "Notebook · key to update"],
        "Walk the 71 recorded keystrokes. The pin and current pointer can have the same label even when the source has changed. Only a fresh review can authorize the new value.",
    ),
    "mixed": (
        13,
        ["Requested left", "Observed left", "Sample time"],
        "First accelerated drag. Compare the last sampled boundary before each next move. A striped bar means no clean reading. A scaled preview can show a new split while the browser still uses its old width.",
    ),
    "remote": (
        2,
        ["Payload received", "Verified so far", "Receiver decision"],
        "Step forward twice. A partial block and then a corrupt block arrive at the same offset. Only verified bytes advance the bar. This replays events, not elapsed time.",
    ),
}
BUILD = """# From the Gentrix checkout; fresh unprivileged shell. Keep all sandboxes enabled.
set -euo pipefail
D=$PWD/lab/desktop; N=$D/next; I=$D/integrated; T=$(mktemp -d)
export CARGO_TARGET_DIR="$T/target"
# Required: absolute TRIAL_ELECTRON, HISTORY_LAVAPIPE (software Vulkan ICD).
source "$N/selection/build.sh"
# For B only: CEF_ROOT = extracted CEF SDK; GHOSTTY_PREFIX = libghostty-vt prefix.
sh "$I/build-owner.sh" "$T"
sh "$D/cef/build.sh" "$CEF_ROOT" "$T/cef"
mkdir "$T/qt"; (cd "$T/qt" && qmake6 "$I/qt/trial.pro" && make -j4)
cargo build --locked --release --manifest-path "$D/gpui/Cargo.toml" --bin gentrix-gpui
cargo build --locked --release --manifest-path "$D/rune/Cargo.toml" --bin rune-studio
export TRIAL_OWNER="$T/owner" TRIAL_CEF="$T/cef/cef-host" TRIAL_QT="$T/qt/gentrix-qt"
export TRIAL_RUNE="$T/target/release/rune-studio" TRIAL_GPUI="$T/target/release/gentrix-gpui"
# For C only: export TRIAL_BAY=/absolute/path/to/bay (Rust offline Process Draft).
# Private Weston per test. Keep displays :191–196 free. No user X session.
run_study() (
  mkdir -m700 "$T/run-$1"
  export GENTRIX_WESTON_SOCKET="$T/run-$1/integrated-gl"
  XDG_RUNTIME_DIR="$T/run-$1" weston -B headless --renderer=gl --no-config \\
    --width="$2" --height=900 --fake-seat --shell=kiosk -S integrated-gl -i 0 & west=$!
  trap 'kill "$west" 2>/dev/null || :' EXIT
  timeout 10 sh -c 'until test -S "$GENTRIX_WESTON_SOCKET"; do sleep .1; done'
  bash "$N/$1/run.sh" "$T/$1"
)
run_study inspect 1344
run_study mixed 2304
run_study remote 1344
# Use a fresh T for another set. Review screenshots before sharing; exclude logs.
python3 "$D/publish.py" --check  # checks the checked-in studies, not your new timings"""


def player(key):
    start, fields, caption = TRACES[key]
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in CLIENTS.items())
    labels = "".join(f"<div><dt>{name}</dt><dd></dd></div>" for name in fields)
    return f'''<div class="trace-card" data-trace="{key}">
        <header><span class="count">Replay · XWayland</span><select aria-label="{CHAPTERS[key]} client">{options}</select></header>
        <output aria-live="polite"></output><div class="trace-bar" aria-hidden="true"></div><dl>{labels}</dl>
        <div class="seek"><button class="ghost">Back</button><input type="range" value="{start}" aria-label="{CHAPTERS[key]} event"><button class="ghost">Next</button></div>
        <p>{h(caption)}</p></div>'''


def workflows(document, table, figure, bullets, caution):
    parts = []
    evidence = {}
    for number, key in enumerate(TRACES, 1):
        report = read(f"{key}/report.json")
        src = evidence[key] = read(f"{key}/results.json")
        if key == "inspect":
            assert all(
                {r["client"] for r in path} == set(CLIENTS) for path in src.values()
            )
        elif key == "mixed":
            assert {(r["client"], r["backend"], r["round"]) for r in src} == {
                (name, backend, i)
                for name in CLIENTS
                for backend in ("gpu", "xvfb")
                for i in range(1, 4)
            }
        else:
            assert all(
                set(src[backend]["clients"]) == set(CLIENTS)
                for backend in ("gpu", "xvfb")
            )
        items = []
        for im in report["images"]:
            label = im["caption"].split(" · ")[0]
            items.append((label, figure(f"next/{key}/{im['file']}", im["caption"])))
        body = player(key) + tabs("capture-" + key, items)
        for block in report["tables"]:
            assert all(len(row) == len(block["columns"]) for row in block["rows"])
            body += (
                f"<h3>{h(block['title'])}</h3>"
                + table(block["columns"], block["rows"])
                + f"<p>{h(block['caption'])}</p>"
            )
        body += (
            caution(*report["limits"])
            + f'<button class="ghost" data-download="{key}">Download {CHAPTERS[key]} · JSON ↓</button>'
        )
        parts.append(section(number, key, report["title"], report["lead"], body))
    body = table(
        ["Boundary", "Design consequence", "Next failure to force"],
        [
            [
                "Selection",
                "Keep the exact source, selector and revision apart from the cursor. Bind approval to its recipient and lifetime.",
                "Change a file during the read. Test multiple simultaneous recipients and an external provider that disappears after accepting a request.",
            ],
            [
                "Input",
                "A mirror opens read-only. A transfer must account for the original pre-edit, not just the text we can see.",
                "Kill either view during a grant, reconnect from another host and replay a stale keystroke. Use a real CJK candidate window and a screen reader.",
            ],
            [
                "Recovery",
                "A retained live page and a freshly opened URL need different status labels. Never promise unsaved browser text from a saved profile.",
                "Lose a process during a real form edit, with and without site support. Keep the user informed before recycling pages.",
            ],
            [
                "Remote access",
                "Fetch a bounded view first. Copy only on explicit request. Persist verified progress separately from the current authorization.",
                "Use two physical machines. Change identity, fill the target disk and restart both ends in the middle of a large copy.",
            ],
            [
                "Bay",
                "Account for the full stopped-Draft read before calling anything incremental. Export is not migration.",
                "Test a bounded guest data API, then rehearse a checkpointed clone. Keep the source until destination validation and explicit cutover.",
            ],
        ],
    )
    body += "<h3>Why the desktop decision stays open</h3>" + bullets(
        [
            "Electron and Qt Quick both exposed parked forms. Verify whether a keyboard or screen reader can actually reach them. The Electron inspector also needs a separate accessibility-on control.",
            "GPUI and Rune exposed the two browser values and exclusive Review focus through the CEF path. Neither exposed the Vim text markers in this trial. Run native terminal review separately from guest review.",
            "GTK 4 now runs the whole desk. Its Xvfb drag showed only two distinct target positions in every round. Measure real compositor timing and layout cost before changing the divider design.",
            "Qt Quick returned the combined accent in this specific undisturbed-caret test. The other four paths produced different character sequences. None of this clears real IME, screen-reader, packaging or licensing gates.",
        ]
    )
    parts.append(
        section(
            4,
            "decisions",
            "What the evidence changes",
            "These are proposed product rules, not claims that Gentrix already implements the prototypes as a shipping desktop.",
            body,
        )
    )
    body = "<h3>Measured setup · 24 December 2026</h3>" + bullets(
        [
            "Linux x86-64, Ryzen 7 5800X, Radeon RX 6800 XT. Python 3.14, Python Xlib, Pillow, PyGObject and D-Bus, AT-SPI, XTEST, Xvfb, Weston GL, XWayland, xauth, xdpyinfo, glxinfo and setxkbmap. Separate homes, session buses and displays. Concurrent load was not controlled.",
            "Electron 44.11.2, GTK 4.24.2 with WebKitGTK 2.54.4 (API 6.0), Qt 6.12.1 with WebEngine 6.140.0, GPUI 0.3.0 and Rune b6c9b4de from the locked Rust trees. CEF Linux x64 minimal 156.0.35+gee5e2fa, Chromium 156.0.8078.149. Use Git, Cargo, C++20, pkg-config, CMake, Ninja, qmake6, ATK and XCB development headers.",
            "Mixed: libghostty-vt 1.0.2, Vim 9.2.1453 and Codex CLI 0.174.0. A real shell, not a security sandbox. Use a disposable account. If WebKitGTK is privately staged, TRIAL_GTK_ROOT points to the package root containing usr; the optional launcher needs Bubblewrap overlay support.",
            "Remote: Rust Bay adapter v1 with process_draft_offline, batch and transfer, private registry, delegated cgroup, Linux user and network namespaces, iproute2 and netem. The separate host-only size control is not a Bay result.",
        ]
    )
    body += "<h3>Probes that changed the method</h3>" + bullets(
        [
            "An initial X11 lookup failed when a transient window disappeared between enumeration and inspection. The driver skips only vanished windows and still requires a real 960 × 644 surface and the selected pixel.",
            "An exploratory accent test clicked the field on return. Qt replaced alpine with é. That mixed caret selection with focus. The recorded sequence places the caret at End and returns without clicking. It does not rule out loss when the user clicks.",
            "Electron logged GLib shutdown assertions and virtual-display VSync warnings despite successful checks. A clean return code does not clear those diagnostics. Failure logs can contain local paths and are not embedded.",
        ]
    )
    body += details("Build and run from the Gentrix checkout", BUILD)
    for key in TRACES:
        body += details(
            CHAPTERS[key] + " · runner", (ROOT / key / "run.sh").read_text()
        )
    body += details(
        "Shared presenter builds", (ROOT / "selection/build.sh").read_text()
    )
    body += "<p>The data buttons export the original event records. Each screenshot opens at full size. No profile, shell transcript, browser credentials or external media is required to read this file.</p>"
    parts.append(
        section(
            5,
            "reproduce",
            "Reproduce the three studies",
            "Each runner writes to a new private directory. Replays use saved observations and never start a process.",
            body,
        )
    )
    return document(
        "Workspace trials",
        "What survives?",
        "Point at one value, lend an editor to Focus, then lose a connection. Follow the same operations through five desktop clients. No toolkit chosen.",
        parts,
        CHAPTERS,
        evidence,
        [
            ("5", "desktop clients"),
            ("710", "inspection keys"),
            ("30", "mixed journeys"),
            ("10", "delayed exports"),
        ],
        figure(
            "next/inspect/rune-image-upright.webp",
            "Rune · Inspecting an oriented JPEG. The selected evidence is one EXIF tag, not the photograph.",
        ),
        css=(ROOT / "workflows.css").read_text(),
        script=(ROOT / "workflows.js").read_text(),
    )
