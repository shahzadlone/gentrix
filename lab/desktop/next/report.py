"""Build two stand-alone studies from reviewed evidence. No live services or remote assets."""

import json
from html import escape as h
from math import ceil
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
DISPLAY = {"gpu": "Accelerated XWayland", "xvfb": "Xvfb · software requested"}
CLIENTS = {
    "qt": "Qt Quick",
    "electron": "Electron",
    "rune": "Rune + CEF",
    "gpui": "GPUI + CEF",
}
MODES = {
    **CLIENTS,
    "gpui-live": "GPUI · live reflow",
    "gpui-noax": "GPUI · bridge off",
    "gpui-full": "GPUI · full frames, bridge off",
}


def read(file):
    return json.loads((ROOT / file).read_text())


def section(number, key, title, lead, body):
    return f'<section id="{key}"><div class="count">Study {number:02}</div><h2>{h(title)}</h2><p class="deck">{h(lead)}</p>{body}</section>'


def tabs(key, items):
    buttons = []
    panels = []
    for index, (name, body) in enumerate(items):
        ident = f"{key}-{index}"
        buttons.append(
            f'<button aria-pressed="{str(index == 0).lower()}" aria-controls="{ident}">{h(name)}</button>'
        )
        panels.append(f'<div id="{ident}"{" hidden" if index else ""}>{body}</div>')
    return '<div class="toggle">' + "".join(buttons) + "</div>" + "".join(panels)


def details(label, command):
    return f"<details><summary>{h(label)}</summary><pre><code>{h(command)}</code></pre></details>"


def chapter(key, base, number, table, figure, bullets, caution):
    r = read(f"{base}/report.json")
    images = [figure(f"next/{base}/" + im["file"], im["caption"]) for im in r["images"]]
    body = ""
    for i, t in enumerate(r["tables"]):
        assert all(len(row) == len(t["columns"]) for row in t["rows"])
        body += (
            f"<h3>{h(t['title'])}</h3>"
            + table(t["columns"], t["rows"])
            + f"<p>{h(t['caption'])}</p>"
        )
        if images and i == 1:
            body += (
                '<div class="gallery">' + "".join(images) + "</div>"
                if len(images) > 1
                else images[0]
            )
    body += "<h3>Interpretation</h3>" + bullets(r["findings"]) + caution(*r["limits"])
    body += details("Reproduce this chapter", r["commands"])
    body += (
        "<p>"
        + " · ".join(
            f'<a href="{h(ref["url"])}">{h(ref["title"])}</a>' for ref in r["sources"]
        )
        + "</p>"
    )
    return section(number, key, r["title"], r["lead"], body)


def middle(values):
    return f"{median(values):,.1f}"


def comparisons(src, table):
    pages = []
    for backend, name in DISPLAY.items():
        rows = []
        for key, label in CLIENTS.items():
            runs = [
                r
                for r in src["journeys"]
                if (r["client"], r["backend"]) == (key, backend)
            ]
            assert sorted(r["round"] for r in runs) == [1, 2, 3]
            for r in runs:
                assert r["same_pty"] and r["real_shell"] and r["split_restored"]
                assert (
                    r["preserved_drafts"] == 2
                    and r["replacement_drafts"] == 0
                    and set(r["profile_return"]) == {"work", "review"}
                )
                assert (
                    len(r["pixels_ms"]) == 6
                    and r["matrix"]["changed"]
                    and not r["off"]["changed"]
                )
            rows.append(
                [
                    label,
                    middle(r["headers_ms"] for r in runs),
                    middle(r["live"]["pss_mib"] for r in runs),
                    middle(x for r in runs for x in r["pixels_ms"]),
                    middle(r["recover_ms"] for r in runs),
                    middle(r["reopen_ms"] for r in runs),
                    middle(r["matrix"]["cpu_pct"] for r in runs)
                    + " / "
                    + middle(r["off"]["cpu_pct"] for r in runs),
                ]
            )
        body = table(
            [
                "Studio · 3 runs each",
                "Headers ms",
                "PSS MiB",
                "Vim paint ms",
                "Unpark ms",
                "New client ms",
                "Matrix on / off CPU %",
            ],
            rows,
        )
        body += "<p>Median of each client’s three fresh journeys. Paint pools 18 single-key framebuffer changes. PSS apportions shared memory. CPU counts 100% per core over short windows; process churn can change attribution.</p>"
        rows = []
        for key, label in MODES.items():
            runs = [
                r for r in src["drags"] if (r["mode"], r["backend"]) == (key, backend)
            ]
            assert sorted(r["round"] for r in runs) == [1, 2, 3]
            if key == "gpui":
                assert all(r["survivor"] for r in runs)
            moves = [s for r in runs for s in r["sweeps"]]
            assert len(moves) == 18 and all(len(s["issued"]) == 24 for s in moves)
            samples = [p for s in moves for p in s["samples"]]
            uncertain = sum(p[1] is None for p in samples)
            payload = (
                "—"
                if not runs[0].get("full_bytes")
                else f"{100 * sum(r['payload'] for r in runs) / sum(r['full_bytes'] for r in runs):.1f}%"
            )
            rows.append(
                [
                    label,
                    f"{uncertain:,} / {len(samples):,}",
                    middle(s["settle_ms"] for s in moves),
                    f"{sum(r['early'] == 'hit' for r in runs)} / 3",
                    payload,
                    middle(r["warm"]["pss_mib"] for r in runs),
                ]
            )
        body += "<h3>Dragging two live documents</h3>" + table(
            [
                "Bridge · 18 sweeps each",
                "Unclear samples",
                "Settle ms",
                "Early hit",
                "Wire / full",
                "Warm MiB",
            ],
            rows,
        )
        body += "<p>Three launches × six paths including reversal and clamping. Unclear = a read without the expected continuous two-color seam. It need not be a blank frame. Settle = release to three consecutive reads confirming both real page widths. Early hit is a separate click probe. A smaller CEF payload is not a smaller GPU upload: this GPUI adapter reconstructs full images. A dash means no comparable pipe measurement.</p>"
        rows = []
        for data in src["pressure"]:
            if data["backend"] != backend:
                continue
            for r in data["clients"]:
                series = r["samples"]
                assert data["seconds"] == len(series) == 30 and len(r["keys_ms"]) == 60
                assert r["cycles"][-1]["cycles"] == 100 and min(r["history"]) >= 9900
                assert len(r["after_park"]) == 4 and all(
                    len(d) == 2 for d in r["after_park"]
                )
                paint = sorted(k[1] for k in r["keys_ms"])
                rows.append(
                    [
                        CLIENTS[r["client"]],
                        middle(s["client_cpu"] for s in series),
                        middle(s["pss"] for s in series),
                        paint[ceil(0.95 * len(paint)) - 1],
                        middle(r["recover_ms"]),
                        r["cycles"][0]["pss"],
                        r["cycles"][-1]["pss"],
                        f"{r['live_after_stop']} / {r['zombies']}",
                    ]
                )
        assert len(rows) == 4
        body += "<h3>Four workspaces · eight PTYs · eight pages</h3>" + table(
            [
                "Client",
                "Busy CPU %",
                "PSS MiB",
                "Paint p95 ms",
                "Recover ms",
                "Cycle 1 MiB",
                "Cycle 100 MiB¹",
                "Live / zombies",
            ],
            rows,
        )
        body += "<p>Three real producers flood terminals for 30 seconds while a fourth workspace edits Vim. CPU and client PSS are medians over 30 samples, paint p95 is nearest rank across 60 keys. Recover is the median of four windows. ¹ After closing three windows, compare the remaining client at cycles 1 and 100. Growth alone does not establish a leak. Process counts at the end include only observed descendants.</p>"
        pages.append((name, body))
    return tabs("backend", pages)


def experiments(document, table, figure, bullets, caution, setup):
    paths = {
        "keeper": "../../keeper",
        "storage": "../../storage",
        "history": "history",
        "field": "field",
        "qt": "qt",
    }
    src = {key: read(path + "/results.json") for key, path in paths.items()}
    src["journeys"] = read("../integrated/results/results.json") + read(
        "studio/journeys.json"
    )
    src["drags"] = [
        r for r in read("../integrated/boundaries/results.json") if r["mode"] in CLIENTS
    ] + read("studio/drags.json")
    src["pressure"] = [
        read("../qualification/load/" + backend + ".json") for backend in DISPLAY
    ] + read("studio/load.json")
    chapters = {
        "decision": "Decisions",
        "keeper": "PTY ownership",
        "storage": "Catalog",
        "history": "GPUI baseline",
        "studio": "Desktop comparison",
        "field": "GPUI field trials",
        "qt": "Qt & input",
        "repeat": "Reproduction",
    }
    body = table(
        ["Question", "What the probes support", "Still unproven"],
        [
            [
                "Who owns a running session?",
                "A small Rust keeper independent of the control node and UI.",
                "Recovery after keeper loss, reboot or a different kernel.",
            ],
            [
                "Which store?",
                "Keep SQLite WAL as the local reference. Both candidates met the tested durability boundaries.",
                "A reason to trade the simpler reference for Defra, or a safe production downgrade.",
            ],
            [
                "Which desktop?",
                "No selection. Compare Electron, GPUI, GTK 4, Qt Quick and Rune on the same tasks. The integrated traces here cover four, not GTK.",
                "Safe IME switching, stable public accessibility hooks, mixed physical displays and distribution.",
            ],
            [
                "What does a pane own?",
                "A view, not necessarily a shell. Keep selections, grants and layout outside the renderer.",
                "Native file promises and cross-host round trips. See the companion Panes study.",
            ],
        ],
    )
    body += "<p>The keeper and storage studies are independent, not one deployed service. The desktop tests still use the earlier two-PTY Rust owner and local browser fixtures. No model turn was submitted. A matched test is not a matched machine load: some measurements overlapped other studies.</p>"
    parts = [
        section(
            1,
            "decision",
            "Separate the decisions",
            "Replacing the interface, restarting the control process and losing the terminal owner are three different failures.",
            body,
        )
    ]
    for i, key in enumerate(("keeper", "storage", "history"), 2):
        parts.append(chapter(key, paths[key], i, table, figure, bullets, caution))
    captures = [
        ("editor", "Vim and both independent browser documents."),
        ("agent", "Inbox and the actual Codex CLI draft. No model call."),
        ("split", "Two edited browser drafts after the drag."),
        ("park", "Hidden surfaces; the PTY still receives output."),
        ("recovered", "Same Vim and both browser drafts."),
        ("reattached", "New client: Vim survived. Form drafts did not."),
        ("loss", "Induced Work renderer loss; Review still responds."),
    ]
    body = tabs(
        "capture",
        [
            (stem.capitalize(), figure("next/studio/" + stem + ".webp", caption))
            for stem, caption in captures
        ],
    )
    body += "<h3>Compare by rendering path</h3>" + comparisons(src, table)
    body += bullets(
        [
            "All six GPUI journeys kept both page drafts on park and neither draft after client replacement. Both storage markers returned. The controller reapplies the split; this is not autonomous layout recovery.",
            "The live GPUI path had a clean accelerated seam in this run. The preview did not. Software results differ. Do not promote one policy across backends from a single drag.",
            "The surviving browser still accepted edits after all six default GPUI Work crashes. Browser accessibility trees do not make terminal cursors readable.",
        ]
    )
    body += caution(
        "Earlier Qt, Electron and Rune results are reference cohorts, not interleaved reruns. PSS, startup and CPU vary with caches and other clients. No physical presentation timing. GPUI uses a bounded frame queue and its own renderer. Rune-only polling, mailbox and graphics APIs are not GPUI features.",
        "The five terminal engine profiles measure parsers, not GUI clients. GPUI presents libghostty-vt output; it is not a sixth emulator. The new keeper and catalog tests are headless. The earlier desktop pressure harness includes the previous owner’s 1/10/100 PTY controls in the download.",
    )
    parts.append(
        section(
            5,
            "studio",
            "Same work, different desktop",
            "GPUI 0.3.0 hosts two browser surfaces beside Rust-owned Vim and Codex. Compare the recorded steps, then switch between accelerated and software runs.",
            body,
        )
    )
    for i, key in enumerate(("field", "qt"), 6):
        parts.append(chapter(key, paths[key], i, table, figure, bullets, caution))
    body = details("Existing build prerequisites and private display", setup) + details(
        "Run the GPUI comparison", (ROOT / "studio/run.sh").read_text()
    )
    body += "<p>Each study above includes its own procedure. The JSON download includes individual samples, reference trials used here and the sanitized records behind the component reports. Never redistribute profiles, private logs, executable bundles or user session data.</p>"
    body += bullets(
        [
            "Require a row for each of the five clients in future comparisons. Complete GTK’s integrated workspace path. Mark missing evidence explicitly rather than substituting a WebKit engine test. The companion pane study exercises all five.",
            "Next gates: IME with a pending composition during focus loss and park, cursor review over wrapped wide text, 1× → 2× re-rasterization, file drops from another process, and a clean offline install with complete notices. Require physical hardware and reader-user validation before sign-off.",
        ]
    )
    parts.append(
        section(
            8,
            "repeat",
            "Replay without touching a personal session",
            "Use disposable displays on Linux. Build and measure the current clients; leave the dated control recordings immutable.",
            body,
        )
    )
    return document(
        "Runtime & desktop",
        "Who keeps the work?",
        "Crash the client, replace the control process, fill a disk and move input between live panes. GPUI joins the desktop trials; the Rust owner and two databases face independent failure tests.",
        parts,
        chapters,
        src,
        [
            ("2", "Rust ownership designs"),
            ("2", "Native stores"),
            ("144", "GPUI boundary sweeps"),
            ("200", "GPUI park cycles"),
        ],
        figure(
            "next/studio/split.webp",
            "GPUI · two real CEF documents and an unsaved Vim buffer. Select to enlarge.",
        ),
    )
