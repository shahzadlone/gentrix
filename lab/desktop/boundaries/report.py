"""A cross-study index and continuity checks for the desktop lab."""

import json
from html import escape
from pathlib import Path
from statistics import median

from matrix.report import NAMES
from next.report import details, section, tabs

from .editing import report as editing
from .scaling import report as scaling
from .scheduling import report as scheduling
from .transport import report as transport

HERE = Path(__file__).resolve().parent


def good(row):
    return sum(not (left or right) for _, left, right, *_ in row["frames"])


def status(test):
    if scaling.passed(test):
        return "Fit + hit"
    if scaling.visual(test):
        return "Image only"
    return "Miss" if test["steps"] else "No view"


def tile(anchor, label, value, context, warning=False):
    return (
        f'<a class="{"warn" if warning else ""}" href="#{anchor}"><small>{label} ↗</small>'
        f"<strong>{escape(value)}</strong>{escape(context)}</a>"
    )


def compare(data):
    picks = []
    schedule = scheduling.summarize(data["scheduling"])
    proof = data["checkpoint"]
    groups = {
        key: {r["client"]: r for r in proof[key]["clients"]}
        for key in ("accelerated", "fallback", "active")
    }
    for name, label in NAMES.items():
        times = schedule[name]
        full, urgent = [
            scheduling.ms(times[arm]["prefix"]) for arm in ("full", "urgent")
        ]
        editor = data["editing"][name]
        route = editor["route"]
        recipient = route["recipient"]
        resized = route["steps"]["review"]["split"] != 560
        exposed = {"left", "right"} <= set(editor["steps"]["right"]["at"]["hits"])
        visual = data["scaling"]["clients"][name]
        current = visual["direct"]
        alternate = (
            proof["optimized"] if name == "dioxus" else proof["variants"].get(name)
        )
        other = (
            f"Control: {status(alternate['direct'])}"
            if alternate
            else f"Fixed X: {status(visual['compat'])}"
        )
        a, b = [good(groups[key][name]) for key in ("accelerated", "fallback")]
        resident = groups["active"][name]
        cells = [
            tile(
                "scheduling",
                "Typing",
                f"{full} → {urgent} ms",
                "Median visible prefix · 120 queued → 30 urgent",
            ),
            tile(
                "editing",
                "Review key",
                "Split moved"
                if resized
                else "Draft"
                if recipient == "draft"
                else recipient,
                "Where the next r went" if not resized else "r stayed in the draft",
                recipient != "draft" or resized,
            ),
            tile(
                "editing",
                "AT-SPI",
                "Both drafts" if exposed else "Incomplete",
                "Structured view only · neither guest exposed",
                not exposed,
            ),
            tile(
                "checkpoint",
                "Gents",
                f"{a} / 13",
                "GPU pair checks · " + str(b) + " / 13 on Xvfb",
                a != 13 or b != 13,
            ),
            tile(
                "scaling",
                "Wayland",
                status(current),
                other,
                not scaling.passed(current),
            ),
            tile(
                "parking",
                "Guest CPU",
                " → ".join(
                    f"{resident[k]['cpu'][1]:g}%" for k in ("hidden", "suspended")
                ),
                "One core · paint off → timers stopped",
            ),
        ]
        picks.append(
            (
                label,
                f'<div class="profile"><header><h3>{label}</h3><small>Linux / release workspace</small></header><div class="readouts">{"".join(cells)}</div></div>',
            )
        )
    return (
        tabs("profile", picks)
        + "<p>Choose a host, then a measurement to inspect the trial. Amber marks an observed gap, not a ranking. The editor, browser guests, packaging and compositor differ across tests. A diagnostic control is never counted as a release pass.</p>"
    )


def guarded(proof, baseline, table):
    rows = []
    passes = 0
    attempts = 0
    for key, label in NAMES.items():
        before = baseline[key]["route"]
        group = proof["guards"][key]
        attempts += len(group)
        after = group[-1]
        passed = after["stage"] == "pass"
        passes += passed
        rows.append(
            [
                label,
                before["recipient"],
                before["steps"]["review"]["split"],
                after.get("recipient", "—"),
                after["steps"].get("review", {}).get("split", "—"),
                "Codex 1" if passed else after["stage"],
                len(group),
            ]
        )
    return (
        f"<h3>Control · separate editing from navigation</h3><p>Repeat the review key in a new session. On <strong>{passes}/15</strong> desks the next r stayed in the draft, the split stayed at 560 px and an intentional switch sent y to the first Codex prompt. No prompt was submitted. {attempts} launches including any startup failures.</p>"
        + table(
            [
                "Host",
                "Before · r",
                "Width",
                "Guarded · r",
                "Width",
                "Explicit · y",
                "Launches",
            ],
            rows,
        )
        + "<p>The control changes the broker, not Orca or the release client. While editing, withhold non-letter commands rather than treating a bare direction as navigation. Withhold 4 too, then enter command mode in the harness and deliver the same 4 through the normal dispatch path. Verify the first prompt, the other three prompts and both drafts. This isolates routing, not a complete editor: digits need a text path, Ctrl+A can still arrive as a, and a real client needs lossless key events, explicit mode entry and assistive semantics.</p>"
    )


def replay(proof, figure, table, bullets):
    images = [
        (
            "preedit",
            "Compose",
            "01 · The left composer shows ni. It is not yet saved. Review belongs to a different renderer.",
        ),
        (
            "move",
            "Resize",
            "02 · The split moves from 560 to 656 px while the left composition is still active.",
        ),
        (
            "commit",
            "Commit",
            "03 · Commit 你好. The draft now includes those characters, not ni.",
        ),
        (
            "select",
            "Select",
            "04 · Select north backwards. Save range 7–12 and direction with the committed revision.",
        ),
        (
            "pending",
            "Replace",
            "05 · Start composing xi over north. The field and its last committed value now disagree.",
        ),
        (
            "lost",
            "Crash",
            "06 · Kill the left renderer before commit. Remove its image and revoke its writer. The right process stays up.",
        ),
        (
            "replace",
            "Rebind",
            "07 · Review has accepted r. The new left process restores the committed text and selection, not xi.",
        ),
        (
            "park",
            "Park",
            "08 · After x replaces north, park both panes, destroy the views and reject input. Vim stays visible.",
        ),
        (
            "resumed",
            "Return",
            "09 · Reopen from the checkpoint. Typing y after x gives Trail: xy你好. There is no parked z.",
        ),
    ]
    records = [
        r for seat in ("accelerated", "fallback") for r in proof[seat]["clients"]
    ]
    assert all(
        r["phase"] == "complete"
        and r["provisional"] == [True, True]
        and r["stale"] == 3
        and r["automatic_range"] == [0, 0, "forward"]
        and len(r["frames"]) == 13
        for r in records
    )
    assert all(
        r["events"][-1] == ["compositionend", None, False] and r["one_key"][1] == 22
        for r in records
    )
    body = "<p>These are nine actual Qt Widgets captures from one run, not a reconstruction. Choose a moment, then click the image to zoom. Both panes use the local Gents composer with fixture transcripts and sending disabled.</p>"
    body += tabs(
        "scene",
        [
            (title, figure(f"boundaries/checkpoint/{name}.webp", caption))
            for name, title, caption in images
        ],
    )
    body += "<h3>What is safe to save?</h3>" + bullets(
        [
            "All 60 provisional edits reached the draft-change callback. Recording every change would save unfinished input. The diagnostic host kept the durable candidate separate, advanced it on explicit commit with matching text, and checked the revision before reapplying the saved range.",
            "The new renderer started at 0–0, forward, in all 30 journeys. Restoring text alone is insufficient. After explicit restoration, x replaced north rather than inserting at the beginning. All 90 obsolete writer attempts were rejected. The checkpoint stayed in the running owner; this is not disk durability.",
            "Electron DevTools generated composition events in the offscreen textarea. The composing input was trusted but compositionend was not. An initial pilot expecting a trusted end event failed. Do not infer OS candidate-window placement, automatic shortcut handling or a universal commit detector from the scripted boundary.",
        ]
    )
    body += (
        '<h3>One missing letter, almost no average error</h3><div class="lens">'
        + "".join(
            figure(f"boundaries/checkpoint/{key}.webp", caption)
            for key, caption in [
                ("old", "Previous · held back"),
                ("new", "Current · r received"),
                ("diff", "Absolute RGB difference"),
            ]
        )
        + "</div>"
    )
    body += "<p>Three 6× crops of the right pane. Comparing the previous image against the new one changed only <strong>22 of 198,852 pixels</strong> by more than 8 in any channel. The mean error was 0.01448/255 on GL and 0.01444 on Xvfb. A mean below 2 would accept both stale frames. This is a negative control, not an observed dropped letter. Use a content revision and presentation acknowledgement in the product, not a screen scan.</p>"
    rows = []
    for name, label in NAMES.items():
        pair = [r for r in records if r["client"] == name]
        timings = []
        for op in ("replace", "recover"):
            times = [f[4] for r in pair for f in r["frames"] if f[0] == op]
            timings.append(" / ".join(f"{v:.0f}" for v in times))
        rows.append([label, " / ".join(str(good(r)) for r in pair), *timings])
    body += f"<h3>{sum(good(r) for r in records)} of 390 two-pane checks matched</h3><p>Each pair is GL / Xvfb. Counts are out of 13. Times are one guest round trip in milliseconds, including capture and transfer to the probe, before native paint. A renderer may be ready while its host shows the wrong content.</p>"
    body += table(["Host", "Pairs matched", "Rebind one · ms", "Reopen two · ms"], rows)
    failed = [
        f"{r['client']} · {seat}: {op} · {a:,} / {b:,}"
        for seat in ("accelerated", "fallback")
        for r in proof[seat]["clients"]
        for op, a, b, *_ in r["frames"]
        if a or b
    ]
    return (
        body
        + details(
            "Failed pair checks · left / right pixels over tolerance", "\n".join(failed)
        )
        + "<p>XTEST delivered the letter keys to the host, which forwarded the replies to the guest. After the status pulse, poll both root interiors for up to 450 ms, excluding 5 px edges. Every visible pixel must agree within 8/255 per channel. Withdrawal requires more than width × 100 pixels to differ from the former view; that is not proof of redaction. The lower grid is sampled from a real Vim job but held fixed here. Check the editor study for live Vim input.</p>"
    )


def intervention(proof, table):
    rows = []
    for name, control in proof["controls"].items():
        logs = [item for value in control.values() for item in value["allocations"]]
        chart = control["transport"]["observations"]
        rows.append(
            [
                {"stock": "Instrumented", "reset": "Clear cache", "slots": "Two slots"}[
                    name
                ],
                sum(item[0] == "MISS" for item in logs),
                sum(item[0] == "RESERVE" for item in logs),
                f"{good(control['test']['observations'])} / 13",
                control["stream"]["observations"]["stage"],
                " / ".join(str(len(item["events"])) for item in chart),
            ]
        )
    return (
        "<p>In the accelerated Floem build the title changed even when pane pixels disappeared. We kept the release result, then compared three private builds of the same renderer on the same workloads. The first only logged allocation failures. The second cleared cached images on reuse. The third allocated by pane, not by image identity.</p>"
        + table(
            [
                "Floem · debug",
                "Misses",
                "Reservations",
                "Gents",
                "Live stream",
                "Full / damage events",
            ],
            rows,
        )
        + "<p>The live control uses two animated web pages, key routing, eight resizes, park, replay and renderer replacement. A stage name other than pass identifies the stop. The chart test expects 18 full and 29 damage events. Logs count allocation attempts across the three workloads, not distinct visible failures.</p>"
        + "<p>Two 688 × 448 rectangles fit the known maximum in the test atlas. Reuse each origin, upload only the current extent and forget both reservations on clear. This avoids wiping unrelated images. The same build also survived native display changes. This narrows the cause to how this integration handles changing textures, not toolkit viability. Production needs bounded pools by surface and format, completion fences, eviction and a failure path for oversize content. No speed claim from a debug run.</p>"
    )


def variants(proof, release, table):
    rows = []
    for name in sorted(proof["variants"]):
        test = proof["variants"][name]
        change = {
            "electron": "Remove forced 1×",
            "dioxus": "Logical pointer",
            "floem": "Two slots",
        }.get(name, "Wayland build")
        rows.append(
            [
                NAMES[name],
                change,
                status(release["clients"][name]["direct"]),
                *(status(test[key]) for key in ("direct", "compat", "hidpi")),
            ]
        )
    rows.append(
        [
            "Dioxus Native",
            "Logical · release",
            status(release["clients"]["dioxus"]["direct"]),
            *(status(proof["optimized"][key]) for key in ("direct", "compat", "hidpi")),
        ]
    )
    return (
        "<h3>Seven controlled changes · 24 more journeys</h3>"
        + table(
            ["Desk", "Change", "Original native", "New native", "Fixed X", "X -hidpi"],
            rows,
        )
        + "<p>Fit + hit requires the entire sequence, including return. Image only means the pointer test did not pass. No view means the measurement never reached the first image. The Rust controls use debug builds unless indicated; Electron uses the same runtime. Dioxus converts physical pointer coordinates using the destination window scale before rounding. The debug build missed deadlines even at the first stop, so we also rebuilt the change using the original release profile. Both runs are retained. Do not compare latency across profiles.</p>"
    )


def parking(proof, table):
    panels = []
    for seat, title in [("active", "Accelerated"), ("software", "Xvfb")]:
        batch = proof[seat]["clients"]
        rows = []
        for r in batch:
            row = [NAMES[r["client"]]]
            for field in ("hidden", "suspended", "stream"):
                row.append(
                    " / ".join("—" if v is None else f"{v:g}" for v in r[field]["cpu"])
                    if field in r
                    else "—"
                )
            row.extend(
                [
                    sum(r["hidden"]["paints"]),
                    r["suspended"]["memory"][1]["pss_mib"],
                    r["resume_ms"],
                ]
            )
            rows.append(row)
        cpus = [median(r[k]["cpu"][1] for r in batch) for k in ("hidden", "suspended")]
        panels.append(
            (
                title,
                f"<p>Median guest CPU: <strong>{cpus[0]:g}% → {cpus[1]:g}%</strong> of one core. Both page clocks kept ticking on all 15 hosts after stopPainting. None advanced after explicit suspension.</p>"
                + table(
                    [
                        "Host",
                        "Paint off",
                        "Suspended",
                        "Streaming",
                        "Paints off¹",
                        "Guest MiB",
                        "Resume ms",
                    ],
                    rows,
                ),
            )
        )
    return (
        "<p>Park two clocks running at 30 and 12 updates/s. Stop publishing their images and revoke input. Then ask the pages to stop their timers too. Finally reject the old frames, reopen, stream and type a. Each CPU pair is host / guest process tree, in percent of a core.</p>"
        + tabs("cost", panels)
        + "<p>¹ Actual paint callbacks during paint-off. Both paths reported painting disabled. GL delivered none, yet clocks still ran. Xvfb continued delivering paint callbacks. After explicit suspension both clocks and callbacks stopped on both paths. The guest retained memory. GL Floem recovered the initial pair but timed out during streaming; its missing value is not zero.</p>"
        + "<p>One fixed-order second per state after 150 ms settling, 100 Hz process accounting, missing CPU if the PID set changes. PSS is proportional memory for the guest tree while suspended. Resume includes the host shortcut through both optical tags. Excludes compositor, Rust owner, GPU energy and harness. Short shared-machine windows are not battery estimates. Suspend decorative work by agreement; never silently suspend a terminal job or agent because its tab is parked.</p>"
    )


def monitor(proof, table):
    events = proof["long"]
    series = [r for r in events if r["event"] == "sample"]
    rows = []
    for name, label in NAMES.items():
        group = [r for r in series if r["client"] == name]
        assert [r["epoch"] for r in group] == list(range(len(group)))
        first, last = group[0], group[-1]
        rows.append(
            [
                label,
                len(group),
                f"{first['pss_mib']} → {last['pss_mib']}",
                max(r["pss_mib"] for r in group),
                f"{first['fds']} → {last['fds']}",
                scheduling.percentile([r["remap_ms"] for r in group]),
                max(r["key_ms"] for r in group),
            ]
        )
    return (
        f"<p><strong>{max(r['seconds'] for r in series) / 3600:.2f} of 8 hours</strong> · {len(series):,} observations including initial attachment. Frozen at the last complete group of 15. The same independent presenter monitor continues between publications. It briefly remaps each hidden presenter and tests a key every two minutes, not a continuously busy guest.</p>"
        + table(
            ["Host", "Samples", "PSS MiB", "Peak", "FDs", "Remap p95 ms", "Max key ms"],
            rows,
        )
        + f"<p>{sum(r['unreadable'] for r in series)} unreadable process observations. First and last samples are not a leak test; proportional memory changes with other processes. This snapshot cannot establish eight-hour reliability.</p>"
    )


def continuity(document, table, figure, bullets, caution):
    data = {
        k: json.loads((HERE / k / "results.json").read_text())
        for k in ("scheduling", "transport", "editing", "scaling", "checkpoint")
    }
    proof = data["checkpoint"]
    chapters = {}
    parts = []

    def add(key, short, title, lead, body):
        chapters[key] = short
        parts.append(section(len(parts) + 1, key, title, lead, body))

    def study(module, key):
        return module.section(data[key], table, bullets, details)

    add(
        "compare",
        "Compare",
        "Follow one host.",
        "The same desktop can display every character and still send the next one to the wrong session.",
        compare(data),
    )
    add(
        "editing",
        "Input & access",
        "Where did the letter go?",
        "A screen-reader review command should not move the divider or change which terminal receives input.",
        study(editing, "editing") + guarded(proof, data["editing"], table),
    )
    add(
        "checkpoint",
        "Crash replay",
        "Keep the selection.",
        "A live composition, a resize, one lost renderer and a park. What should the next key replace?",
        replay(proof, figure, table, bullets),
    )
    add(
        "scheduling",
        "Typing latency",
        "Separate typing from motion.",
        "Compare changing geometry, new content, key handling and the time the correct draft first became visible.",
        study(scheduling, "scheduling"),
    )
    add(
        "transport",
        "Image traffic",
        "Follow the bytes.",
        "Two independent producers update the same workspace. A smaller packet into the broker need not mean a smaller upload to the client.",
        study(transport, "transport"),
    )
    add(
        "slots",
        "Texture reuse",
        "Two panes, two slots.",
        "A controlled test of why a responsive header can sit above a blank pane.",
        intervention(proof, table),
    )
    add(
        "scaling",
        "Display moves",
        "Move without relaunching.",
        "Keep two images, a divider and three pointer targets aligned while the output density changes.",
        study(scaling, "scaling") + variants(proof, data["scaling"], table),
    )
    add(
        "parking",
        "Parked CPU",
        "Hidden is not idle.",
        "Measure the host and guest separately, then check what happens when the panes return.",
        parking(proof, table),
    )
    add(
        "resident",
        "Long run",
        "Between visits.",
        "A partial snapshot of the independent long-running presenter test.",
        monitor(proof, table),
    )
    add(
        "decision",
        "Next gate",
        "Protect the next keystroke.",
        "Keep Rust in charge of sessions. Make input ownership, accessibility and visible content agree before ranking desktop clients.",
        bullets(
            [
                "Prioritize the editor inside the workspace. Preserve the physical and logical key, modifiers, composition state and focus generation. Reader and editor commands must not silently become pane shortcuts. Test late events across a focus change, not just successful typing.",
                "Bind a committed revision, selection direction and writer lease together. Reject stale updates and require a fresh image after a change of ownership. Keep a structured, accessible editor available when a guest cannot expose one.",
                "Dispatch input independently of animation. Carry damage to the final upload, bound texture reuse and measure actual presentation. Stop unnecessary guest work explicitly, while keeping user jobs alive.",
                "Retest at changing logical sizes, with real OS input methods and assistive technology on physical Linux, macOS and Windows desktops. Require recovery, signed delivery and rollback before choosing a toolkit.",
            ]
        )
        + caution(
            "These are engineering builds and local fixtures on one shared Linux workstation. No user account, paid model, physical display scanout or power meter was used. Independent lanes ran concurrently; small timing differences are not rankings.",
            "The release controller is deliberately simple. A limitation in its key protocol, in a particular build or in the offscreen adapter is not proof of a toolkit limitation. The tests do not establish production session durability.",
        )
        + details(
            "Reproduce and inspect",
            "See research/desktop-trial.md → Workspace continuity in the Gentrix repository for build prerequisites, commands, controls and export paths. Use All data · JSON for the observations behind this report. The standalone HTML makes no network requests.",
        ),
    )
    return document(
        "Continuity",
        "The next key.",
        "Can you resize, review, park and recover a workspace without losing a letter or typing into the wrong session? Compare 15 hosts and replay a real renderer failure.",
        parts,
        chapters,
        data,
        [
            ("15", "Desktop hosts"),
            ("204", "Scheduling trials"),
            ("390", "Gents pair checks"),
            ("69", "Display journeys"),
        ],
        figure(
            "boundaries/checkpoint/replace.webp",
            "After a renderer crash · north is selected again. The other composer kept its new letter.",
        ),
        css=(HERE / "study.css").read_text(),
    )
