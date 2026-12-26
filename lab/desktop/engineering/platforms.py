"""Keep independent release controls distinct from the new workspace adapters."""

from .report import ARMS, NAMES, read, page, IMAGE, panels, cards, details
from .delivery import report as shipping
from .input import report as input_lab
from .native import report as hosted


def evaluation(row):
    frames = [f for state in row["states"] for f in state["frames"]]
    if len(frames) != 6:
        return row.get("diagnostic", row.get("error", "Incomplete"))
    if not all(f["matched"] for f in frames):
        return "Image mismatch"
    if any(f.get("pointer") is None for f in frames[1:]):
        return "No pointer"
    deviation = max(
        abs(a - b)
        for frame in frames[1:]
        for a, b in zip(frame["pointer"], (810, 246), strict=True)
    )
    if deviation > 3:
        return f"Off by {deviation} px"
    if row["exit"] != 0:
        return "Exit " + str(row["exit"])
    return "Pass" if not deviation else f"Pass · ±{deviation}px"


def displays(data, table, bullets, caution):
    rows = []
    for k, label in ARMS.items():
        native = data["native"][k]
        extra = data["enabled"].get(k)
        before = data["hotplug"].get(k)
        chosen = extra or native
        states = chosen["states"]
        density = "—"
        if len(states) == 6:
            frames = states[2:4]
            density = " / ".join(
                f"{f['surfaces'][0]['density'][0]:g}×" if f.get("surfaces") else "—"
                for f in frames
            )
        rows.append(
            [
                label,
                evaluation(before) if before else "—",
                evaluation(native),
                evaluation(extra) if extra else "—",
                density,
                evaluation(data["bridged"][k]),
            ]
        )
    return (
        table(
            [
                "Host",
                "Earlier release",
                "Direct",
                "Extra feature",
                "Idle / redraw",
                "Via Xwayland",
            ],
            rows,
        )
        + bullets(
            [
                "Start with one headless Sway output at 1,344 × 900, then create a second 2,016 × 1,350 output at 150%. Move the live workspace, observe it without another application frame, then send a changed view. Disable that output. Repeat the silent and active observations at 100%. This is an output change, not an in-place zoom.",
                "A pass requires six matching screen states, normal exit and five logical pointer reports within three pixels of (810, 246). Test the geometry after moving, after changing content and again after withdrawal. Read back each output via grim. The density column comes from the first observed surface at 150%, not a claim that fonts have more detail.",
                "The earlier release used its own split and content checks. On that build Dioxus reported (1215, 369), physical instead of logical pixels. Floem missed the final image. Rune and Dear ImGui had no press report. These failures should not be counted as new-adapter passes.",
                "The engineering adapter switches among three actual workspace captures. Compare 168 × 112 thumbnails after normalizing the output to logical size. Require each mean channel difference below 3/255. This catches a stale scene, not subtle blur. Floem uses Tiny Skia. The alternate column compiles the explicit Wayland feature against each of four otherwise identical Rust programs.",
                "Vizia initially allocated a 2,016 × 1,350 buffer at 150% but painted the 1,344 × 900 image into its top left corner. Scaling the scene to the actual view bounds and converting input back to logical coordinates passed all five pointer checks. The failed run is retained in displays.unscaled.",
                "The bridge moves one fixed-size nested Xwayland server together with its app. It can preserve input even when no native Wayland window is possible. It cannot claim native per-monitor scale, sharp high-density text or an accessible tree.",
            ]
        )
        + caution(
            "This test never touches a login session. It cannot measure physical connector timing, hardware cursor positions, color profiles, actual display blur or macOS and Windows coordinate systems."
        )
        + details(
            "Physical retest · requires a second connected display",
            """Use an isolated lab login, two independently scaled physical displays and disposable drafts.
Do not point a headless test harness at a regular desktop. Repeat for each presenter,
including the separate Qt Quick build. Record the build, backend, OS, display scales
and refresh rates. Do not publish monitor serials or personal desktop captures.

1. Start on 100%. Mark a split, focus the right shell and enter a draft without submitting.
   Put a different draft in its neighbor. Record the shell identity and focus announcement.
2. Drag halfway across the 150% boundary, reverse direction, then finish on the second screen.
   Compare a stationary frame and the first changed frame. Check the caret and pointer
   against the divider, tab map and browser target. Record physical and logical coordinates.
3. Begin composition, move again and unplug the second cable during the drag. Require
   a reachable window, released drag capture and no input reaching the other pane.
   Commit once on the correct shell or explicitly cancel and retain the original draft.
4. Reconnect at a different position. Confirm one writer, both drafts and the original job.
   Repeat with the reverse scale order and unequal refresh rates. Record clipping,
   stale pixels, blur, unexpected focus changes, and the first correctly targeted input.

Only a real connector change counts. Use a camera or external timing equipment for
scan-out delay. Keep missing runs separate from failed ones.""",
        )
        + details(
            "Reproduce all four display arms",
            """# From Gentrix root in the desktop matrix environment. Provide absolute paths.
# Sway 1.12, wlroots, Wayland scanner, wlr-protocols, Xwayland, grim, Xlib,
# Xauthority, X11 tools, DBus, Mesa, TRIAL_ELECTRON and TK_LIBRARY required.
# WLR_XML optionally locates wlr-virtual-pointer-unstable-v1.xml.
D=lab/desktop/engineering/displays
P=$R/fullA/pictures
bash "$D/run.sh" "$MATRIX/release" "$R/stock"
bash "$D/run.sh" "$B/release" "$R/direct" --scenes "$P"
bash "$D/run.sh" "$B/release" "$R/bridge" --scenes "$P" --x11
bash "$D/backends.sh" "$B" "$R/variants"
bash "$D/run.sh" "$R/variants" "$R/extra" egui iced slint vizia --scenes "$P"
# Four fresh output folders. build uses the offline Cargo cache. Keep the variant lock digests.
# The nested display needs an unused :846; the launcher rejects an occupied seat.""",
        )
    )


def platforms(document, table, figure, bullets, caution):
    from .composed import report as pty
    from .rollover import report as upgrade

    data = {
        key: read(key)
        for key in ("input", "displays", "delivery", "composed", "rollover")
    }
    data["hosted"] = hosted.evidence()
    tests = data["displays"]

    def count(key):
        return sum(evaluation(x).startswith("Pass") for x in tests[key].values())

    def card(k):
        rows = []
        if k in NAMES:
            rows.append(("Original editors", *input_lab.metric(data["input"], k)))
            rows.append(("Original installer", *shipping.metric(data["delivery"], k)))
        for key, title in (
            ("hotplug", "Original display"),
            ("native", "Workspace · direct"),
            ("enabled", "Optional Wayland feature"),
            ("bridged", "Workspace · Xwayland"),
        ):
            if k not in tests[key]:
                continue
            row = tests[key][k]
            phase = evaluation(row)
            points = [
                "%s,%s" % tuple(f["pointer"])
                for state in row["states"]
                for f in state["frames"]
                if f.get("pointer")
            ]
            rows.append(
                (
                    title,
                    phase,
                    "Logical coordinates: " + " → ".join(points)
                    if points
                    else "No verified pointer series.",
                    not phase.startswith("Pass"),
                )
            )
        return cards(rows + hosted.compare(data["hosted"], k))

    chapters = {
        "compare": (
            "Compare",
            "Separate the presenter from the editor",
            "Choose a host. Only the original 15 have the original editor and installer evidence. The additional Quick client never inherits Qt Widgets results.",
            panels("client", [(label, card(k)) for k, label in ARMS.items()]),
        ),
        "native": (
            "Native seats",
            "Can the desktop draw and take input after an update?",
            "Run each presenter on macOS and Windows. Check the window, the actual F8 receipt and the installer separately. All results are included offline; job numbers open the public evidence.",
            hosted.desktop(data["hosted"], table, bullets, caution),
        ),
        "consoles": (
            "Native terminals",
            "A draft must outlive its first writer",
            "Separate the native terminal from the presentation test. Put two different frontends in front of the same job, without starting another shell or supplying the original draft to the replacement.",
            hosted.terminals(data["hosted"], table, bullets, caution),
        ),
        "outputs": (
            "Displays",
            "Move a silent pane",
            "Change the output without forcing a repaint. Then send fresh content and withdraw the second output. Test actual pixels and delivered coordinates independently.",
            displays(tests, table, bullets, caution),
        ),
        "input": (
            "Input and speech",
            "Did editing stay in the right pane?",
            "Real Orca, Fcitx, AT-SPI and keyboard layout changes. A shared GTK control is a separate architecture, not evidence that a toolkit’s own editor is accessible.",
            input_lab.section(data["input"], table, bullets, details),
        ),
        "pty": (
            "Composed input",
            "From a composed word to a shell",
            "Route international input through an explicit writing boundary, independently of which host presents the workspace.",
            pty.section(data["composed"], table, bullets, details),
        ),
        "install": (
            "Distribution",
            "Install the tested build",
            "Interrupt activation, roll back and reopen the actual release. Distinguish launcher integrity, runtime dependencies and license evidence.",
            shipping.section(data["delivery"], table, bullets, details),
        ),
        "replace": (
            "Updates",
            "Replace the running frontend",
            "Retain the original shell while changing what the next desktop will run.",
            upgrade.section(data["rollover"], table, bullets, details),
        ),
    }
    return page(
        document,
        "Desktop qualification",
        "The next key",
        "A moving pane must keep its input, a reader must announce the right field and an update must leave the user’s work intact. Compare the results without borrowing a pass from a different build.",
        chapters,
        data,
        [
            ("15", "Original adapters"),
            (
                f"{count('native')} + {count('enabled')}",
                "Direct passes · base + rebuilds",
            ),
            (f"{count('bridged')} / 16", "Bridged journeys"),
            ("1", "Physical output connected"),
        ],
        figure(
            IMAGE + "iris-theme.webp",
            "Iris · the active split is wider than the other, and the map follows the divider.",
        ),
    )
