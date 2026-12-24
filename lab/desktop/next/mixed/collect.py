"""Build the reviewed, identifier-free evidence for the mixed study."""

import json
import shutil
import sys
from math import ceil
from pathlib import Path
from statistics import median

LABELS = {
    "electron": "Electron",
    "gpui": "GPUI",
    "gtk": "GTK 4",
    "qt": "Qt Quick",
    "rune": "Rune",
}
DISPLAY = {"gpu": "XWayland", "xvfb": "Xvfb"}


def table(title, columns, rows, caption):
    return {"title": title, "columns": columns, "rows": rows, "caption": caption}


def middle(values):
    return f"{median(values):.1f}"


def collect(root):
    runs = []
    images = []
    performance, access, restoration, composition, resources = [], [], [], [], []
    for app, label in LABELS.items():
        for backend, display in DISPLAY.items():
            group = []
            for i in range(1, 4):
                path = root / backend / f"{i}-{app}"
                record = json.loads((path / "record.json").read_text())
                assert (record["client"], record["backend"], record["round"]) == (
                    app,
                    backend,
                    i,
                )
                assert (
                    len(record["handoff"]) == 7 and record["load"]["view_updates"] > 0
                )
                assert len(record["load"]["drag"]["issued"]) == 24
                assert record["load"]["drag"]["width"] in (670, 671)
                assert len(record["load"]["keys_ms"]) == 8
                group.append(record)
            runs.extend(group)
            loads = [r["load"] for r in group]
            keys = [key for r in loads for key in r["keys_ms"]]
            screens = sorted(pair[1] for pair in keys)
            performance.append(
                [
                    label,
                    display,
                    middle(k[0] for k in keys),
                    middle(screens),
                    screens[ceil(0.95 * len(screens)) - 1],
                    " / ".join(str(r["drag"]["distinct"]) for r in loads),
                    middle(r["drag"]["settle_ms"] for r in loads),
                ]
            )
            pss = [r[part]["pss_mib"] for r in loads for part in ("desktop", "focus")]
            resources.append(
                [
                    label,
                    display,
                    middle(r["busy_cpu"] for r in loads),
                    middle(r["idle_cpu"] for r in group),
                    "Unavailable"
                    if None in pss
                    else middle(
                        r["desktop"]["pss_mib"] + r["focus"]["pss_mib"] for r in loads
                    ),
                    middle(r["live_ms"] for r in loads),
                    middle(r["view_updates"] for r in loads),
                    middle(r["view_bytes"] / 1024 for r in loads),
                ]
            )
            access.append(
                [
                    label,
                    display,
                    sum(r["review"]["values"] for r in group),
                    sum(r["review"]["focus"] for r in group),
                    sum(r["access"]["editor"] for r in group),
                    sum(r["mirror_access"] for r in group),
                    sum(bool(r["parked_access"]["fields"]) for r in group),
                    sum(len(r["recovered_access"]["fields"]) == 2 for r in group),
                ]
            )
            restoration.append(
                [
                    label,
                    display,
                    middle(r["recovery_ms"] for r in group),
                    middle(r["reopen_ms"] for r in group),
                    *(
                        sum(r[k] for r in group)
                        for k in ("parked_forms", "profiles", "forms", "pty_drafts")
                    ),
                ]
            )
            if backend == "xvfb":
                composition.append([label, *(r["dead_key"] for r in group)])
        name = app + ".webp"
        shutil.copyfile(root / "gpu" / f"1-{app}" / "load.webp", root / name)
        images.append(
            {
                "file": name,
                "caption": f"{label} · After the 24-step drag. Left: two real browser documents and an unsaved Vim edit. Right: a separate client of the same toolkit, showing the two linked sessions and a live PTY stream.",
            }
        )
    pairs = len(runs) * 2
    report = {
        "title": "One desk, two windows, one writer",
        "lead": f"Across {len(runs)} journeys, {sum(r['parked_forms'] for r in runs)}/{pairs} browser drafts survived parking. Replacing the desktop restored {sum(r['profiles'] for r in runs)}/{pairs} profile markers but only {sum(r['forms'] for r in runs)}/{pairs} form values. The original Rust owner retained {sum(r['pty_drafts'] for r in runs)}/{pairs} unsaved terminal states.",
        "images": images,
        "tables": [
            table(
                "What recovered?",
                [
                    "Client",
                    "Display",
                    "Park → visible ms",
                    "New client ms",
                    "Parked forms",
                    "Profiles",
                    "New forms",
                    "PTY drafts",
                ],
                restoration,
                "Three journeys per row. Last four columns count matching values out of six. Each browser checks a per-profile localStorage marker, a unique document ID, its exact width and a draft. The two terminal states are an unsaved Vim line and an unsent Codex prompt. Recovery includes the test click; new client ends at visible browser headers, before validating documents. Times are medians.",
            ),
            table(
                "Who could type?",
                ["Step", "Required observation"],
                [
                    [
                        "Observe",
                        "Switch to Codex with Down. Enter refused while the fixture owns an unsent draft. V with no grant changes neither PTY.",
                    ],
                    [
                        "Take control",
                        "Select Vim and press Enter. X sent to the original window reached the relay and was rejected. V in Focus appeared in the original Vim buffer.",
                    ],
                    [
                        "Release",
                        "Enter returned input. Replaying the grant failed. The original appended a, forming ridgeva, then eight live keys completed ridgevalidation.",
                    ],
                    [
                        "Park",
                        "Typing hidden changed neither PTY. An owner edit still reached Vim. Both original pages returned with the same drafts at 670 / 430 px.",
                    ],
                    [
                        "Leave with control",
                        "Claim again, then exit the mirror without explicitly releasing. Typing here in the original succeeded. The old grant failed.",
                    ],
                    [
                        "Replace",
                        "Detach the desktop, edit through the owner and attach a fresh process. Verify original shell and foreground PIDs, both unsaved states and another edit without writing the buffer to disk.",
                    ],
                ],
                "Every transition was asserted in each run. The common Python relay, not the toolkit, enforces input ownership. The disposable fixture supplies its known dirty flags. This is not automatic detection in arbitrary terminal programs.",
            ),
            table(
                "What can assistive technology see?",
                [
                    "Client",
                    "Display",
                    "Values",
                    "Focus",
                    "Editor",
                    "Mirror",
                    "Parked visible",
                    "Recovered",
                ],
                access,
                "Counts out of three. AT-SPI: both browser values match; Review alone reports focus; terminal text contains both source markers; a mirror row contains altitude; at least one parked field remains discoverable (undesired); both field names return. A visible node is not proof that a reader announces it correctly.",
            ),
            table(
                "A pending accent crosses windows",
                ["Client", "Trial 1", "Trial 2", "Trial 3"],
                composition,
                "Software display only, US International. Start at the end of alpine in the Work browser. Type dead acute, switch X focus to the mirror, refuse an input request, return without a mouse click and press e. Record the actual field, then verify it again after parking. This tests neither a full IME candidate UI nor a transfer of the composition to the terminal.",
            ),
            table(
                "Editing and moving at the same time",
                [
                    "Client",
                    "Display",
                    "Grid ms",
                    "Screen ms",
                    "p95 ms",
                    "Widths / 24",
                    "Settle ms",
                ],
                performance,
                "Grid and screen are medians across 24 letter presses per row; p95 is the 23rd sorted screen sample. Wait for the exact Vim suffix, then a changed terminal crop. This can include cursor motion and polling, not physical key-to-photon latency. Each drag requests 24 five-pixel steps at 60 Hz. Widths are observed intermediate or final positions by round; settle is median release to the final visible seam, not page reflow.",
            ),
            table(
                "What did the two clients cost?",
                [
                    "Client",
                    "Display",
                    "Active CPU %",
                    "Rest CPU %",
                    "PSS MiB",
                    "Sample ms",
                    "Updates",
                    "Sent KiB",
                ],
                resources,
                "Medians. Active covers the eight keys and drag with two windows. Rest samples 600 ms after closing Focus, with Matrix and page timers still running. CPU = percent of one core for processes present at both endpoints. Proportional memory sums both client trees after the drag; no driver, compositor, PTY owners or guaranteed coverage of detached helpers. A second owner streams 12 lines every 20 ms; at most seven recent samples travel with each 12-row view about every 50 ms. Updates are writes, not confirmed presents.",
            ),
        ],
        "limits": [
            "Real shells, Vim, Codex CLI, browser engines and a separate investigation window on one private 2304 × 900 display. No model call, real credential, arbitrary app, running VM, durable service, physical keyboard, battery or remote machine.",
            "GTK 4 now has a real integrated client with two WebKitGTK NetworkSessions. Electron uses WebContentsViews, Qt Quick uses WebEngine, and GPUI and Rune use the shared CEF host. These are specific builds, not comparisons of abstract toolkits.",
            "Input leases are serialized at the lab relay, not at a hardened production boundary. No simultaneous writers across hosts, crash halfway through a grant, unrelated dirty-state detection or real IME commit protocol was tested.",
            "Order rotates over three rounds, reversed on Xvfb. Display runs overlapped on one machine. Timings are short observations, not independent steady-state estimates. Headless XWayland acceleration does not identify every subprocess renderer.",
        ],
        "commands": "source lab/desktop/next/selection/build.sh\nbash lab/desktop/next/mixed/run.sh NEW_OUTPUT_DIR",
    }
    for key, data in [("report", report), ("results", runs)]:
        (root / f"{key}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
