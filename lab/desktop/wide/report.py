"""Standalone comparative lab book for the wider presenter cohort."""

import json
from html import escape as h
from math import ceil
from pathlib import Path
from statistics import median

from next.report import details, section, tabs

HERE = Path(__file__).resolve().parent
DISPLAYS = {"gpu": "Accelerated XWayland", "xvfb": "Software Xvfb"}
CHAPTERS = {
    "inside": "Gents in a split",
    "loss": "What survives",
    "faults": "Under load",
    "lab": "Pressure test",
    "reader": "Access & focus",
    "transfer": "Files & Bay",
    "toolkits": "19 toolkit profiles",
    "monitor": "Resident monitor",
    "method": "Scope & replay",
}


def access(row):
    entries = row["inspect"]["reader"].values()
    return [sum(int(x[k]) for x in entries) for k in ("row", "focused")]


def compare(key, data, make):
    return tabs(key, [(label, make(data[mode])) for mode, label in DISPLAYS.items()])


def performance(row):
    runs = row["optimized"]
    if not all("keys_ms" in t for t in runs):
        return ["incomplete", "—", "—", "—", "—", "—"]
    hits = sorted(k for t in runs for k in t["keys_ms"])
    memory = [r["warm"]["pss_mib"] for r in runs]
    return [
        f"{median(r['ready_ms'] for r in runs):.0f}",
        f"{median(memory):.1f}" if None not in memory else "—",
        f"{median(hits):.1f}",
        f"{hits[ceil(len(hits) * 0.95) - 1]:.1f}",
        f"{max(t['drain_ms'] for t in runs) - 1000:.1f}",
        f"{max(t['first_key_after_ms'] for t in runs):.1f}",
    ]


def stress_row(name, row):
    run = row["stress"]
    epochs = run["epochs"]
    fault = run["fault"]
    renderer = run["renderer"]
    return [
        name,
        round(median(t for e in epochs for t in e["visible_ms"]), 1),
        round(median(pair[1] for e in epochs for pair in e["cycles_ms"]), 1),
        " → ".join(str(e["pss_mib"]) for e in epochs),
        f"{fault['pty_drafts']} → {fault['cold_pty_drafts']}",
        "Yes" if renderer["work_reply"] else "No",
        "Both"
        if renderer["vim_edited"] and renderer["review_edited"]
        else "Check trace",
    ]


def platform_cards(items, data, figure):
    buttons = []
    cards = []
    for item in items:
        app = item["id"]
        chosen = app == "slint"
        buttons.append(
            f'<button data-candidate="{app}" aria-pressed="{str(chosen).lower()}" aria-controls="candidate-{app}">{h(item["name"])}</button>'
        )
        shot = ""
        status = "Source review only · no runtime measurements"
        if app in data["gpu"]:
            status = "Measured presenter · both display paths"
            if app in data["inside"]["gpu"]:
                status += " · integrated host"
            shot = figure(
                f"wide/{app}.webp",
                f"{item['name']} on the left. The Gents component on the right is in a separate Electron window in this comparison.",
            )
        fields = "".join(
            f"<dt>{label}</dt><dd>{h(item[k])}</dd>"
            for k, label in [
                ("platforms", "Platform"),
                ("embedding", "Integration"),
                ("access", "Input"),
                ("license", "License"),
                ("risk", "Next gate"),
            ]
        )
        links = "".join(
            f'<a href="{h(url)}" target="_blank" rel="noopener noreferrer">Source {n} ↗</a>'
            for n, url in enumerate(item["urls"], 1)
        )
        cards.append(
            f'<div data-card="{app}" id="candidate-{app}"{"" if chosen else " hidden"}><small class="run-status">{status}</small><h3>{h(item["name"])}</h3>{shot}<dl>{fields}</dl>{links}</div>'
        )
    return (
        '<div class="picker" role="group" aria-label="Inspect a toolkit">'
        + "".join(buttons)
        + "</div>"
        + "".join(cards)
    )


def wide(document, table, figure, bullets, caution):
    data = json.loads((HERE / "results.json").read_text())
    platforms = json.loads((HERE / "platforms.json").read_text())
    data["platforms"] = platforms
    names = {p["id"]: p["name"] for p in platforms}
    hosts = data["inside"]["gpu"]
    assert len(data["gpu"]) == len(data["xvfb"]) == 15 and len(names) == 19
    parts = []

    def add(key, title, lead, body):
        assert key == list(CHAPTERS)[len(parts)]
        parts.append(section(len(parts) + 1, key, title, lead, body))

    add(
        "inside",
        "One workbench, two sessions",
        "The transcript and composer work outside Gents Desktop. Keep Gents responsible for the conversation. Let Gentrix decide where that conversation appears.",
        '<div class="steps-wide"><div><b>01 · Open</b>Two instances of the upstream components, each in its own browser profile above a real Vim buffer and Codex CLI.</div><div><b>02 · Resize</b>Type separate drafts. Drag 550 / 550 to 670 / 430. Park the tab and try typing while hidden.</div><div><b>03 · Return</b>Recover both drafts, add one character in each and type into Vim. Replace the shell without restarting the PTYs.</div></div>'
        + tabs(
            "host",
            [
                (
                    names[k],
                    figure(
                        f"wide/inside-{k}.webp",
                        f"{names[k]} · real single-window split after recovery. Local fixture messages; no model or network account.",
                    ),
                )
                for k in hosts
            ],
        )
        + compare(
            "hostperf",
            data["inside"],
            lambda rows: table(
                [
                    "Workspace host",
                    "First headers · ms",
                    "PSS · MiB",
                    "Drag steps / 24",
                    "Draft lengths",
                    "After restart",
                ],
                [
                    [
                        names[k],
                        r["startup_ms"],
                        r["memory"]["pss_mib"] or "—",
                        r["steps"],
                        " / ".join(map(str, r["draft_lengths"])),
                        " / ".join(map(str, r["after_restart"])),
                    ]
                    for k, r in rows.items()
                ],
            ),
        )
        + "<p>One journey per host and display. PSS covers the desktop process tree, not the independent PTYs. Header detection is not time to usable text. Divider positions come from pixels sampled during the drag; a low count means fewer observed positions, not necessarily lost input.</p>"
        + caution(
            "No authenticated Gents turn was sent. Session messages are fixtures; the real upstream React components render and accept input. This is not a signed provider package or a port of Gents Desktop.",
            "The 15-client test below places a separate window beside each presenter. Only the hosts shown above ran both components in one application window.",
        ),
    )

    add(
        "loss",
        "A draft needs a different owner",
        "Hiding a view, losing its renderer and losing its host are different failures. A hidden window kept the draft. A destroyed renderer did not.",
        table(
            ["Experiment", "What survived", "What did not"],
            [
                [
                    "Switch sessions → view only → edit",
                    "Two distinct lengths: 5 and 10. Returning produced 5.",
                    "No extra writer was created.",
                ],
                [
                    "Hide → recover → type",
                    "First draft advanced to 6. The other stayed at 10.",
                    "Hidden input did not reach the text client.",
                ],
                [
                    "Crash · component memory",
                    "Both live PTYs, their drafts and job identities.",
                    "Both composer lengths dropped to 0.",
                ],
                [
                    "Crash · private host memory",
                    "The replacement recovered lengths 6 and 10.",
                    "Does not protect against host loss.",
                ],
                [
                    "Replace whole workspace",
                    "Profile markers, Vim and Codex sessions.",
                    "Guest form contents, even with persistent profiles.",
                ],
            ],
        )
        + "<p>Each of the 15 presenters ran beside the same isolated Electron component with and without a per-document draft channel, on both display paths. The channel has only load and save, two fixture IDs and an 8 KiB limit. A length check does not prove byte-for-byte durability. Never reconnect by resending a prompt.</p>"
        + bullets(
            [
                "Gents Work: ship a single session view, not another workspace tree. Keep the standalone app for setup, accounts and fleet operations.",
                "Pi Roam: start as a separate authenticated page without the local bridge. All 19 upstream handshake and conformance checks passed, including stale messages and hide/restore. No signed-in Roam service or Gentrix adapter was tested.",
                "Other tools: prefer typed data and authorized actions. Allow reviewed components or isolated pages. Leave uncooperative native applications external.",
            ]
        )
        + '<p><a href="https://github.com/shahzadlone/gentrix/blob/main/design/gui-panes.md">Read the surface contract ↗</a> · <a href="https://github.com/gents-ai/gents/tree/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-chat">Gents source pin ↗</a> · <a href="https://github.com/earendil-works/pi/tree/79ebc061/apps/roam">Pi Roam source pin ↗</a></p>',
    )

    add(
        "faults",
        "The tab came back. Did the process?",
        "These are new runs of the original two-page workspace, not the Gents component. Three streaming blocks and 24 park/recover cycles per host and display. Then a separate process-loss drill.",
        compare(
            "fault",
            data["inside"],
            lambda rows: table(
                [
                    "Host",
                    "Key p50 ms",
                    "Recover p50 ms",
                    "Settled PSS MiB",
                    "PTY drafts¹",
                    "Work replied",
                    "Vim + Review",
                ],
                [stress_row(names[k], r) for k, r in rows.items()],
            ),
        )
        + "<p>¹ Drafts after killing the desktop → after killing the PTY owner. PSS shows three settled readings, not a leak estimate. Work, Review and Vim refer to input after terminating the busy Work renderer. A header is not evidence of recovery.</p>"
        + bullets(
            [
                "A Focus client disappeared mid-command. A new writer rejected the old key. Replacing a presenter must never replay an unacknowledged command.",
                "The second page and editor remained editable. The damaged Work view failed the reply probe. Detect that state explicitly and offer a fresh attachment, not a silent retry.",
                "Recovering the committed journal is not recovering a shell. An unsent PTY draft disappeared with its owner. Show what was restored before inviting more input.",
            ]
        ),
    )

    add(
        "lab",
        "When the viewport is busy",
        "A small, comparable job: render 12 rows, respond to 24 arrow keys, accept 120 updates over one second, then show a final selection and answer Home. Two runs in opposite order within each batch.",
        compare(
            "speed",
            data,
            lambda rows: table(
                [
                    "Presenter",
                    "Start ms",
                    "PSS MiB",
                    "Key p50",
                    "Key p95",
                    "Tail ms",
                    "Home ms",
                ],
                [[names[k], *performance(r)] for k, r in rows.items()],
            ),
        )
        + "<p>Start: launch to first observed selection. PSS: proportional process-tree memory after warm-up. First two columns use the median of two runs. Key: 48 XTEST-to-highlight observations in ms. Tail: worst completion beyond the one-second offered load, including backpressure. Home: slower first post-load key. A final visible frame does not prove all 120 frames painted.</p>"
        + bullets(
            [
                "Iced is the memory control. Slint and GPUI are the next Rust workspace experiments: both exposed selection and focus in the inspection path. Review Slint distribution terms before committing.",
                "egui deserves a high-rate terminal experiment with semantics enabled. Dioxus Native changed materially under optimization. Freya deserves a closer look at redraw scheduling. Do not use development-build timings to exclude them.",
                "Keep Qt Quick as the integrated comparison and Electron as the browser reference. No production selection. A missing key or incorrect recipient blocks a release regardless of median speed.",
            ]
        )
        + caution(
            "The accelerated server used a real GPU. Several presenters still use software rendering. The Xvfb path requested software. Neither is native Wayland, macOS or Windows.",
            "Rust release at opt-level 2, C++ optimized, JVM and interpreter paths as installed. Roughly 4 ms polling resolution; scheduling, shared pages and concurrent work affect the results. No battery, GPU memory or monitor latency ranking.",
        ),
    )

    add(
        "reader",
        "Find the right row. Write to the right pane.",
        "Selection was visible on screen in every successful inspection. Only some adapters exposed both the selected text and focus to the Linux accessibility bus.",
        compare(
            "access",
            data,
            lambda rows: table(
                [
                    "Presenter",
                    "Row / 5",
                    "Focus / 5",
                    "Focus text¹",
                    "Stream updates",
                    "Recover ms",
                    "Reopen ms",
                ],
                [
                    [
                        names[k],
                        *access(r),
                        "Yes" if r["mixed"]["mirror_access"] else "No",
                        r["mixed"]["load"]["view_updates"],
                        r["mixed"]["recovery_ms"],
                        r["mixed"]["reopen_ms"],
                    ]
                    for k, r in rows.items()
                ],
            ),
        )
        + "<p>¹ The independent Focus view exposed an altitude sample in the combined tree. This is not screen-reader speech. A zero in the inspection probe applies to this adapter, not the framework in all configurations. Timing includes the fixed Electron main workspace, not only the presenter.</p>"
        + figure(
            "wide/pressure.webp",
            "A real second PTY produces 600 lines/s. The Slint Focus view receives a bounded projection while the Electron workspace resizes and edits Vim.",
        )
        + bullets(
            [
                "A known dirty Codex draft blocked a writer claim. The old Vim writer was fenced. The new one wrote, released and could not reuse its expired grant. Closing a view returned control.",
                "A preserved browser profile is not a form checkpoint. Both notes survived parking, but neither returned after a fresh desktop. The interrupted Xvfb dead-key sequence yielded ´e rather than é in the common Electron page. This is not an IME pass for the other clients.",
                "AWT required a focus-proxy acknowledgement and a separate image layer. Dear ImGui missed Page Down on both remote runs until key-down was held for 12 ms. Floem intermittently missed accelerated keys, including with a held key. Treat the input issue as open.",
            ]
        ),
    )

    add(
        "transfer",
        "A view is not a copy",
        "Select the last of 150,000 records, reopen it, inspect five resource types, delay a remote read and deliberately damage a separate Bay clone.",
        compare(
            "io",
            data,
            lambda rows: table(
                [
                    "Presenter",
                    "Photo / 4",
                    "Inspect p50 ms",
                    "Last row ms",
                    "View bytes",
                    "Copy s",
                    "Repair KiB",
                ],
                [
                    [
                        names[k],
                        sum(t["exact"] for t in r["inspect"]["photos"].values()),
                        round(median(r["inspect"]["ms"]), 1),
                        r["remote"]["end_ms"],
                        r["remote"]["through_end_bytes"],
                        round(r["remote"]["transfer"]["ms"] / 1000, 2),
                        r["relocation"]["repair"]["repaired_bytes"] // 1024,
                    ]
                    for k, r in rows.items()
                ],
            ),
        )
        + bullets(
            [
                "13 selection actions: pin, navigate away, deny an ungranted or revoked read, refuse a changed source and match the replacement view.",
                "71 inspection actions: Files, Git changes, JSON, quoted CSV and oriented images. Seven approved local disclosures; no agent call. Compare four bitmap states, including provider replacement.",
                "80 ms shaped round trip. Reply 3 beat reply 1. Only 3 was presented. Compare the bounded response with a 7,800,000-byte verified copy, resumed at 2 MiB after interruption.",
                "Separate Process Draft: interrupt, restart, verify retained blocks, refuse a damaged copy, repair, replay without copying and check the source again. No guest-memory transfer or second physical machine.",
            ]
        ),
    )

    add(
        "toolkits",
        "Inspect each candidate",
        "Fifteen native or runtime-backed presenters were exercised. Four more are source reviews. Platform claims describe upstream support, not a Gentrix certification. Follow the linked terms before distribution.",
        platform_cards(platforms, data, figure),
    )

    add(
        "monitor",
        "Parked, not forgotten",
        "Fifteen development clients stay resident on a private Xvfb server. Every two minutes each is remapped, refreshed, sent a real key and checked on screen before being hidden again.",
        '<div class="line"><label class="file-btn">Load samples.jsonl<input id="log-file" type="file" accept=".jsonl"></label><button class="ghost" id="restore-log">Published sample</button></div><p class="run-status" role="status" id="soak-state"></p>'
        + '<div class="table" tabindex="0" role="region" aria-label="Resident samples"><table><thead><tr><th>Client</th><th>Samples</th><th>PSS MiB</th><th>Open FDs</th><th>CPU %</th><th>Worst key ms</th></tr></thead><tbody id="resident-body"></tbody></table></div>'
        + "<p>This is an early snapshot, not an eight-hour verdict. The local loader stays offline. PSS and main-process file descriptors show first → last. CPU is change in live-tree CPU seconds divided by elapsed wall time, with one core equal to 100%. Process churn and page reclaim can lower readings. This exercises view retention, not eight hours of live agent turns.</p>",
    )

    add(
        "method",
        "What would change the decision?",
        "Build the same full split in the strongest Rust candidates. Compare the incremental cost of the first and second authenticated page, not the size of an empty window.",
        table(
            ["Coverage", "Evidence in this edition"],
            [
                [
                    "All 15 · two Linux paths",
                    "Selection, inspection, remote, Process Draft, mixed Focus, Gents sibling, renderer crash and optimized pressure.",
                ],
                [
                    "Integrated Gents · both paths",
                    ", ".join(names[k] for k in hosts)
                    + ". The other presenters are not full browser shells.",
                ],
                [
                    "Recorded controls",
                    "Private displays, synthetic content, real Rust PTYs, no credentials. Exploratory runs overlapped builds. Misses and protocol repairs are reported separately from completed traces.",
                ],
                [
                    "Not repeated for all 15",
                    "Full browser permission, download, crash and shell packaging matrix; native Wayland density and display loss; Fcitx, Orca speech, KVM, multi-host and physical device trials.",
                ],
                [
                    "Not a framework test",
                    "SQLite versus other stores, native agent delivery and Bay guest authority are independent runtime decisions.",
                ],
            ],
        )
        + "<p>Dev presenters in the workflow trials; separate optimized binaries in the pressure table. Two display jobs could overlap. Rune pressure ran as a separate batch. Controls are diagnostic, not statistically independent, and the lab has not certified any toolkit.</p>"
        + details("Reproduce · Linux", (HERE / "replay.sh").read_text())
        + '<p><a href="https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#wide-desktop-trials">Prerequisites, pins and failed controls ↗</a></p><button class="ghost" data-download="all">Download all observations ↓</button>',
    )
    return document(
        "GUI panes",
        "Beyond the shell",
        "Can a Gents conversation live beside a terminal without importing a second desktop? We tested the real components, then broke the renderer to find out which layer must keep your work.",
        parts,
        CHAPTERS,
        data,
        [
            ("15", "measured presenters"),
            (str(len(hosts)), "integrated hosts"),
            ("2", "Linux display paths"),
            ("19", "platform dossiers"),
        ],
        figure(
            "wide/inside-qt.webp",
            "Qt Quick · Two independent Gents composers above the original Vim session. Enlarge to inspect.",
        ),
        css=(HERE / "report.css").read_text(),
        script=(HERE / "report.js").read_text(),
    )
