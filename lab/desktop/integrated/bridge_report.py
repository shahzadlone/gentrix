"""Collect only reviewed traces and two redacted screenshots. Render without runtime dependencies."""

import argparse
import json
import shutil
from html import escape
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
STORE = HERE / "boundaries"
MODES = {
    "direct": "Qt · direct",
    "qt": "Qt · preview",
    "electron": "Electron",
    "stock": "Rune · system",
    "clean": "Rune · clean",
    "preview": "Rune · pixels",
    "rune": "Rune · bridge",
}
SCREENS = {"gpu": "GPU · XWayland", "xvfb": "X11 · Xvfb"}
CHAPTERS = {
    "motion": "Divider replay",
    "handoff": "Page handoff",
    "footprint": "Process cost",
    "access": "Accessible fields",
    "decision": "Recommendation",
    "method": "Reproduce",
}
GOALS = [670, 475, 585, 800, 300, 550]


def validate(rows):
    if not __debug__:
        raise ValueError("enable assertions to check trial integrity")
    required = {(screen, mode, turn) for screen in SCREENS for mode in MODES for turn in range(1, 4)}
    for row in rows:
        mode = row["mode"]
        required.remove((row["backend"], mode, row["round"]))
        assert row["early"] in {"hit", "miss", "wrong"}
        for stamp in ("initial", "warm", "resized"):
            assert row[stamp]["unreadable"] == 0 and row[stamp]["pss_mib"] > 0
        if mode in ("stock", "clean", "preview", "rune"):
            assert 0 < row["payload"] <= row["full_bytes"] and row["frames"] > 0
        if mode == "rune":
            assert row["survivor"] and row["loss"]["count"] == 1
        if row["round"] == 1 and mode in ("direct", "qt", "electron", "rune"):
            for field in ("work", "review", "parked", "recovered"):
                assert "focus" in row[field]
        previous = 550
        for sweep, end in zip(row["sweeps"], GOALS, strict=True):
            assert sweep["start"] == previous and sweep["goal"] == end
            assert len(sweep["targets"]) == len(sweep["issued"]) == 24 and sweep["targets"][-1] == end
            assert sweep["samples"] and len(sweep["after"]) >= 3
            assert sweep["settle_ms"] == sweep["after"][-3][0]
            for _, pos, lw, rw, _ in sweep["after"][-3:]:
                assert abs(pos - end) <= 1 and (lw, rw) == (end, 1100 - end)
            previous = end
    if required:
        raise ValueError(f"incomplete runs: {required}")


def collect():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("gpu", "xvfb", "output"):
        p.add_argument(key, type=Path)
    args = p.parse_args()
    rows = []
    for backend in SCREENS:
        for file in sorted(getattr(args, backend).glob("*/record.json")):
            row = json.loads(file.read_text())
            assert row["backend"] == backend
            rows.append(row)
    validate(rows)
    args.output.mkdir()
    (args.output / "results.json").write_text(json.dumps(rows, separators=(",", ":")) + "\n")
    for mode, shot in [("qt", "expanded"), ("rune", "loss")]:
        shutil.copyfile(args.gpu / f"1-{mode}" / f"{shot}.webp", args.output / f"{shot}.webp")


def section(key, title, lead, body):
    index = list(CHAPTERS).index(key) + 1
    return f'<section id="{key}"><div class="count">0{index} &nbsp; / &nbsp; {CHAPTERS[key]}</div><h2>{escape(title)}</h2><p class="deck">{escape(lead)}</p>{body}</section>'


def choose(key, build):
    buttons = []
    panels = []
    for screen, name in SCREENS.items():
        active = not buttons
        buttons.append(
            f'<button aria-controls="{key}-{screen}" aria-pressed="{str(active).lower()}" data-display="{screen}">{name}</button>'
        )
        panels.append(f'<div id="{key}-{screen}"{"" if active else " hidden"}>{build(screen)}</div>')
    return (
        f'<div class="line"><div class="toggle" role="group" aria-label="{CHAPTERS[key]} display">{"".join(buttons)}</div><small>Three runs per setup</small></div>'
        + "".join(panels)
    )


def timing(group):
    sweeps = [s for row in group for s in row["sweeps"]]
    samples = [x for s in sweeps for x in s["samples"]]
    after = [x for s in sweeps for x in s["after"]]
    unclear = sum(x[1] is None for x in samples)
    positions = median(
        len({x[1] for x in s["samples"] if x[1] is not None and abs(x[1] - s["start"]) > 1})
        for s in sweeps
    )
    layouts = median(len({x[2] for x in s["samples"] if x[2] not in (None, s["start"])}) for s in sweeps)
    delays = [s["settle_ms"] for s in sweeps]
    return [
        f"{unclear:,} / {len(samples):,}",
        f"{100 * unclear / len(samples):.1f}%",
        f"{positions:g}",
        f"{layouts:g}",
    ], [
        f"{median(delays):.1f}",
        f"{max(delays):.1f}",
        f"{sum(x[1] is None for x in after)} / {len(after)}",
        f"{sum(r['early'] == 'hit' for r in group)} / 3",
    ]


def memory(group):
    def value(stage, field):
        return median(r[stage][field] for r in group)

    return [
        value("initial", "processes"),
        value("warm", "processes"),
        value("warm", "renderers"),
        value("warm", "integration"),
        value("warm", "pss_mib"),
        value("resized", "pss_mib"),
    ]


def bytes_sent(group):
    def mib(field):
        return f"{median(r[field] for r in group) / 2**20:.1f}"

    saving = median(1 - r["payload"] / r["full_bytes"] for r in group)
    return [median(r["frames"] for r in group), mib("full_bytes"), mib("payload"), f"{saving:.1%}"]


def fields(group):
    first = group[0]

    def edit(key):
        state = first[key]
        if not state["values"]:
            return "Stale / missing"
        return "Text + focus" if state["focus"] else "Text only"

    return [
        edit("work"),
        edit("review"),
        first["parked"]["count"],
        "Both" if first["recovered"]["values"] else "Incomplete",
    ]


def report(document, table, figure, bullets, caution, versions, commands):
    rows = json.loads((STORE / "results.json").read_text())
    validate(rows)
    groups = {
        (b, m): [r for r in rows if r["backend"] == b and r["mode"] == m] for b in SCREENS for m in MODES
    }

    def compare(b, columns, values, modes=MODES):
        return table(["Client", *columns], [[MODES[m], *values(groups[b, m])] for m in modes], numeric=True)

    def visual(b):
        return compare(b, ["Unclear / reads", "Unclear", "Positions", "Layouts"], lambda g: timing(g)[0])

    def handoff(b):
        return compare(
            b, ["Median ms", "Worst ms", "Unclear / reads", "Early hits"], lambda g: timing(g)[1]
        )

    def footprint(b):
        return (
            compare(b, ["Start", "Warm", "Renderers", "KDE", "Warm MiB", "After MiB"], memory)
            + "<h3>What crossed the pipe?</h3>"
            + compare(
                b,
                ["Paints", "Full MiB", "Sent MiB", "Avoided"],
                bytes_sent,
                ["stock", "clean", "preview", "rune"],
            )
        )

    def accessible(b):
        return compare(
            b,
            ["Work edit", "Review edit", "Parked entries", "Restored"],
            fields,
            ["direct", "qt", "electron", "rune"],
        )

    count = sum(len(s["samples"]) + len(s["after"]) for r in rows for s in r["sweeps"])
    survived = sum(
        r["loss"] == {"count": 1, "focus": True, "values": True} for r in rows if r["mode"] == "rune"
    )
    parts = [
        section(
            "motion",
            "Watch the seam, then the page.",
            "The divider can follow your pointer while the page still thinks it is 550 pixels wide. Compare the two signals, including the first moments after you let go.",
            (HERE / "replay.html").read_text()
            + choose("motion", visual)
            + """<p><b>Try Reverse.</b> Qt and Rune previews follow the pointer while the blue diamond stands still. Electron repaints its layout during the gesture. Rune’s two live controls can show a moving divider ahead of the last matched browser pair, so even a one-pixel line can break the expected color order.</p>
        <p>One row of pixels spans both pages. A clean read needs solid mint and blue regions with at most two intervening pixels at the divider. A hatched read is ambiguous, not necessarily a blank frame. Samples repeat between display updates; these counts are neither frame rates nor independent observations.</p>
        <p><b>Positions</b> counts distinct clean seams outside the starting position ±1 px (the divider itself can add a pixel). <b>Layouts</b> counts distinct painted Work widths other than the starting width. Both take the median over 18 drags. Zero new layouts means the original page was scaled, not reflowed continuously.</p>""",
        ),
        section(
            "handoff",
            "A smooth preview is half the test.",
            "After release, require a clean seam and two pages painted at their target sizes for three consecutive reads. Then verify both real buttons, both unsaved notes and both page identities.",
            choose("handoff", handoff)
            + """<p>Milliseconds to the first read in that stable sequence. “Unclear” is now measured <b>after release</b>, until confirmation. In an extra drop, immediately click the relocated Work button without waiting for paint. A hit requires the right document to answer at 670 px. All 42 clicks hit. The test allows the button to respond asynchronously; it does not measure click latency.</p>
            <p><b>One exception worth keeping:</b> Rune’s full bridge had two unclear post-release reads on Xvfb, despite none while dragging. On the GPU neither preview had an unclear read during or after the drag. Electron’s faster handoff follows real layout work done before release. These are not total rendering times.</p>"""
            + bullets(
                [
                    "Qt direct resizes two independent WebEngine views on every move. The original capture below illustrates why a single bad join matters.",
                    "Qt preview keeps two frozen textures while the splitter moves. Matching GPU allocation size alone failed with padded textures. The new probe expects a layout that fits the viewport, a changed texture key and a matching source rectangle. The 250 ms fallback prevents a stuck overlay, not a bad repaint. Test wide documents separately.",
                    "Rune preview stretches existing textures, requests one new split on release and presents matching guest dimensions together. A pending press is bounded to 150 ms and tied to its target. This is not general input buffering.",
                    "Electron keeps live layout during the drag. For editing a responsive site, seeing breakpoints as you drag is a different capability from a smooth temporary zoom.",
                ]
            )
            + figure(
                "integrated/qt-gap.webp",
                "Earlier Qt direct capture · exposed strip between the two guests. Not counted in this round.",
            ),
        ),
        section(
            "footprint",
            "Where did six processes come from?",
            "The earlier increase happened even without a drag. Leave the pages open, then change one startup policy: whether the isolated CEF profiles load system extensions.",
            bullets(
                [
                    "System: full frames, reflow while dragging, system extensions allowed, accessibility off. Clean: same path with extensions disabled.",
                    "Pixels: no extensions, scaled preview during drag and dirty row bands. Bridge: same path with live accessibility enabled. Only Bridge also terminates a renderer, after the memory samples.",
                    "The installed Plasma integration started native helpers alongside additional renderer processes. Disabling extensions is a useful control, not a claim that every installation has this cost. It would also exclude extensions a user might need.",
                ]
            )
            + """<p>On the GPU, switching from System to Clean cut the median warm process count from 17 to 11: three fewer Plasma helpers and three fewer renderers. Warm PSS fell from 502.4 to 411.8 MiB. Adding the complete bridge still left Rune above both alternatives after resizing.</p>"""
            + choose("footprint", footprint)
            + """<p>Process counts start after both pages appear. Warm measurements follow editing and at least 3.6 seconds since launch; “After” follows all six drags. MiB is proportional resident memory for the desktop process tree, excluding the separate terminal owner and display server. It is not total device or GPU memory. Columns are independent medians.</p>
        <p>For each CEF paint, one full-width strip spans the dirty rows. Width changes force a complete frame. The receiver merges damage even if the UI skips a wake. “Full” prices the <em>same</em> callbacks at four bytes per pixel; “Sent” excludes headers. The avoided percentage is the median within-run reduction. Do not infer CPU or video-memory savings from pipe bytes.</p>""",
        ),
        section(
            "access",
            "Read the edit, not just the label.",
            "A field name alone can hide a broken bridge. Insert a character in the middle, check the reported text and focus, park both documents, recover them, then edit again after a renderer dies.",
            choose("access", accessible)
            + f"""<p>First run on each display. The probe reads named entries through Linux AT-SPI, not the page’s JavaScript. Focus must belong only to the edited field. Parked counts are discoverable entries, not a claim that a particular reader announces them. Restored checks both values.</p>
        <h3>One failed browser, one live sibling</h3><p>In all six Rune bridge runs the Review page kept its original document and accepted a new letter after the Work renderer stopped. In <b>{survived} of 6</b>, only Review remained in the accessibility query with fresh text and focus. The failed document’s private draft was not restored.</p>"""
            + figure(
                "integrated/boundaries/loss.webp",
                "Rune · Work stopped. Review still accepts edits. The two PTYs have a different owner.",
            )
            + """<p>CEF’s offscreen accessibility updates feed an ATK tree under a separate <code>cef-host</code> application. Simply hiding the page left stale values after recovery. The bridge now retires the old tree and requests a new one on restore.</p>
            <p>On both displays Qt and Electron returned the right text but failed the exclusive Review focus check. Their parked fields were still discoverable. Those are follow-up tests for keyboard and screen-reader use, not evidence that typing went to the wrong page.</p>"""
            + caution(
                "This is read-only document exposure. It does not join the Rune shell and guest into one navigable tree, provide text editing actions or bounds, or stitch cross-origin frames.",
                "No human screen-reader session, full IME candidate test, fractional monitor transition or packaged Wayland session ran here.",
            ),
        ),
        section(
            "decision",
            "Choose what the divider promises.",
            "Advance Qt Quick for a terminal-first workspace, not as a final toolkit choice. Keep Electron for live page resizing. The Rust multiplexer stays independent.",
            bullets(
                [
                    "Qt Quick: qualify the retained pair for a terminal-first desktop. Retest rapid second drags, keyboard operation, focus, hidden fields, stalls, and texture identity on other Qt versions. Review module licensing and deployment before committing.",
                    "Electron: keep as the reference when responsive layout must update under the pointer. A native browser component does not automatically guarantee correct focus or hiding.",
                    "Rune + CEF: viable for further Rust-first experiments, not a complete browser host yet. Require a unified accessible route from terminal to page and back, real composition, correct scaling and a maintained extension policy.",
                    "Do not equate Park with saving a page. Replacing the desktop in the previous study preserved Rust-owned terminal sessions, but not unsent browser fields.",
                ]
            ),
        ),
        section(
            "method",
            "Repeat the experiment.",
            "Seven configurations, two private displays and three fresh workspaces each. Every desktop drives the same local pages over isolated storage, with Vim and Codex in two real PTYs. No model request is submitted.",
            f"""<p>{escape(versions)}. Integrated scene: 1344 × 900, 1×. The accelerated path is XWayland inside headless Weston, not native Wayland. Xvfb uses software rendering. CEF delivers software BGRA frames in both.</p>
        <p>Qt logged transient GPU command-buffer failures under Xvfb. The matrix predates a narrow Qt change to cancel a pending click on X11 focus loss or a second press. Separate checks of that guard are not mixed into these runs. The final clients also completed another six-path run and the original park, recover and desktop-replacement journey on each display.</p>
        <p>From the repository root use a fresh shell with Rust 1.100, C++20, Qt Quick/WebEngine and qmake6, XCB headers, libghostty-vt 1.1.0 (set GHOSTTY_PREFIX), Codex CLI 0.174.0, Vim, Electron, Weston, XWayland, Xvfb, XTEST, xauth, mcookie, xdpyinfo, glxinfo, setxkbmap, D-Bus, AT-SPI, Python 3.14 with dbus, Pillow and python-xlib. Set CEF_ROOT to the extracted Linux x64 minimal CEF 156.0.35 distribution. Leave private display numbers 191 and 192 unused.</p>
        <p>Each round rotates the order by two. Per run: 24 pointer requests in approximately 400 ms per path, to 670, back to 475, a double reversal ending at 585, overshoot both limits (800 and 300), then return to 550. A four-pixel stripe encodes each page’s innerWidth. Both stripes and the top border are sampled in a single display read every few milliseconds. The additional immediate click is not part of the timing distribution.</p>
        <details><summary>Build, launch and collect</summary><p>Run from the Gentrix checkout on an isolated Linux account. The examples launch real shells, deliberately stop a test renderer and use fresh disposable profiles. Use ATK and atk-bridge-2.0 development files with the pinned CEF distribution. Do not run on a shared display.</p><pre>{escape(commands)}</pre></details>
        <details><summary>Reading the exported JSON</summary><p><code>runs</code> holds every recorded workspace. Each sweep contains the requested widths and issue times. Rows in <code>samples</code> and <code>after</code> are [milliseconds, seam or null, painted Work width, painted Review width, pixels matching neither header]. The clock resets at release. Null is unavailable, never zero. A deadline miss does not get replaced by a synthesized position. Client logs, paths, profile contents and process IDs are excluded.</p></details>
        <p class="caption">Source: github.com/shahzadlone/gentrix · lab/desktop/integrated/bridge.py · research/desktop-trial.md. The screenshots, trace player, fonts and data are contained in this file.</p>""",
        ),
    ]
    return document(
        "Browser boundaries",
        "Beyond the split",
        "Can two browser panes stay joined without losing the next click? Test Qt Quick and Rune against Electron, then inspect the cost of keeping the pages accessible.",
        parts,
        CHAPTERS,
        {"names": MODES, "runs": rows},
        [
            ("42", "Fresh workspaces"),
            ("252", "Measured drags"),
            (f"{count:,}", "Display reads"),
            ("6", "Renderer stops"),
        ],
        figure(
            "integrated/boundaries/expanded.webp",
            "Qt Quick · both pages repainted at 670 / 430 px, two private notes intact.",
        ),
        css=(HERE / "replay.css").read_text(),
        script=(HERE / "replay.js").read_text(),
    )


if __name__ == "__main__":
    collect()
