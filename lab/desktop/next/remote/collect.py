"""Merge the two display runs and the independent larger transfer."""

import json
import shutil
import sys
from pathlib import Path
from statistics import median

from wire import BLOCK, SIZE

LABELS = {
    "electron": "Electron",
    "gpui": "GPUI",
    "gtk": "GTK 4",
    "qt": "Qt Quick",
    "rune": "Rune",
}
BACKENDS = {"gpu": "XWayland", "xvfb": "Xvfb"}


def table(title, columns, rows, caption):
    return {"title": title, "columns": columns, "rows": rows, "caption": caption}


def collect(out):
    data = {
        key: json.loads((out / key / "results.json").read_text()) for key in BACKENDS
    }
    scale = json.loads((out / "scale.json").read_text())
    source = data["gpu"]["source"]
    assert source["sha256"] == data["xvfb"]["source"]["sha256"]
    times, memory, transfers, images, rtts, first, browsed = (
        [],
        [],
        [],
        [],
        [],
        set(),
        set(),
    )
    samples = []
    for app, label in LABELS.items():
        for key, backend in BACKENDS.items():
            result = data[key]["clients"][app]
            delays = result["rtt_ms"]
            rtts.extend(delays)
            first.add(result["through_first_bytes"])
            browsed.add(result["through_end_bytes"])
            ticks = result["resize"]
            samples.extend(ticks)
            times.append(
                [
                    label,
                    backend,
                    median(delays),
                    result["first_row_ms"],
                    result["newest_ms"],
                    result["end_ms"],
                ]
            )
            memory.append(
                [
                    label,
                    backend,
                    f"{sum(t['requested'] == t['observed'] for t in ticks)}/{len(ticks)}",
                    f"{sum(t['highlight'] for t in ticks)}/{len(ticks)}",
                    result["cpu_ms"],
                    result["memory"]["pss_mib"]
                    if result["memory"]["pss_mib"] is not None
                    else "Unavailable",
                ]
            )
            receipt = result["transfer"]
            assert (
                receipt["status"] == "published" and receipt["published_bytes"] == SIZE
            )
            assert receipt["allowance_exhausted"] == receipt["oversize"] == "quota"
            transfers.append(
                [
                    label,
                    backend,
                    receipt["resume_bytes"],
                    receipt["received_bytes"],
                    receipt["published_bytes"],
                    receipt["ms"],
                ]
            )
        filename = app + ".webp"
        shutil.copyfile(out / "gpu" / filename, out / filename)
        images.append(
            {
                "file": filename,
                "caption": f"{label} · XWayland. Row 150,000 was added inside the offline Draft. The footer reports verification of the entire local download, not just these twelve rows.",
            }
        )
    (initial,) = first
    (incoming,) = browsed
    assert scale["published_bytes"] == 64 * BLOCK and scale["status"] == "published"
    transfers.append(
        [
            "Host only",
            "No viewer",
            scale["resume_bytes"],
            scale["received_bytes"],
            scale["published_bytes"],
            scale["ms"],
        ]
    )
    report = {
        "title": "Remote resources · a survey from Bay over delayed TCP",
        "lead": (
            f"All five presenters opened the same 150,000-row survey on both displays. The first twelve records arrived in {initial:,} response bytes. "
            f"Even after paging and jumping to the last row, only {incoming:,} response bytes had crossed TCP. "
            "An explicit export then exercised a broken connection, a lost grant and a damaged block. The provider served a verified host snapshot, not a live guest."
        ),
        "tables": [
            table(
                "A visible answer on a delayed link",
                [
                    "Viewer",
                    "Display",
                    "RTT ms",
                    "First row ms",
                    "Latest page ms",
                    "End ms",
                ],
                times,
                f"Linux netem delayed loopback by 40 ms each way in a fresh network namespace. Three ping replies per run, median shown (all {len(rtts)}: {min(rtts)}–{max(rtts)} ms). "
                "First row: request to a changed row-number crop after opening the window and warming the connection. Latest page: first Page Down to new row numbers after three keys. End: key to final-row highlight. Each is a single observation. No startup, Bay staging or handshaking in those columns.",
            ),
            table(
                "What stayed responsive during the read?",
                [
                    "Viewer",
                    "Display",
                    "Widths seen",
                    "Highlights seen",
                    "CPU ms",
                    "PSS MiB",
                ],
                memory,
                f"The requested highlight was visible at {sum(t['highlight'] for t in samples)} of {len(samples)} probes. During a page request, four Down keys moved within the current page while X11 widths changed 1000 → 1040 → 1000 → 960 px. "
                f"Samples targeted 16.7 ms after each resize (actual {min(t['sample_ms'] for t in samples)}–{max(t['sample_ms'] for t in samples)} ms). A miss is not a count of dropped compositor frames. "
                "CPU is desktop process-tree tick change from first request through End for processes present at both samples; PSS is a snapshot after End. Excludes provider and display server.",
            ),
            table(
                "Who owned the data and the decision?",
                ["Boundary", "Action", "Observed"],
                [
                    [
                        "Rust Bay · Process Draft",
                        "Enroll a generated 149,999-row folder, network off. Append one row inside the Draft using adapter exec.",
                        "Original still 149,999 rows. Draft command exited successfully.",
                    ],
                    [
                        "Bay host adapter",
                        "Download with a different generation, then the inspected generation.",
                        f"Stale request returned no data. Full {SIZE:,} B download matched the Bay manifest and independent fixture SHA-256.",
                    ],
                    [
                        "TCP provider",
                        "Three deferred page requests; cancel #2 before reading; release newest first.",
                        "#3 and then #1 arrived. The controller presented #3 only; #2 sent no rows.",
                    ],
                    [
                        "View connection",
                        "Request edit, execution, disclosure or bulk export. Present a different revision.",
                        "All four actions denied. Revision rejected. No file contents in any refusal.",
                    ],
                    [
                        "Lost page request",
                        "Press Page Up, then drop the provider socket before its reply.",
                        "The visible rows stayed pixel-identical. A new read verified the pinned revision and the same twelve records. This separate read is excluded from the browsing total.",
                    ],
                    [
                        "Reconnection",
                        "Try to continue the export under a new view-only connection.",
                        "Denied. The trusted controller issued another limited export grant outside TCP.",
                    ],
                    [
                        "Export limits",
                        "Request over 1 MiB, read beyond the file, then ask for one byte after exhausting the new grant.",
                        "Quota, range and quota refusals respectively. No payload.",
                    ],
                ],
                f"Bay ran once per display in a new private registry. Synthetic seed through verified staging: {data['gpu']['source']['stage_ms']} ms and {data['xvfb']['source']['stage_ms']} ms. This up-front host copy is real; only the later TCP read is incremental. Response byte counts include application headers and the superseded page where applicable, not probes, requests, permission checks or TCP/IP headers.",
            ),
            table(
                "Recover the file, not the old permission",
                [
                    "Viewer",
                    "Display",
                    "Resumed at B",
                    "Received B",
                    "Verified B",
                    "Elapsed ms",
                ],
                transfers,
                "The provider closed TCP after two full 1 MiB blocks plus 128 KiB of a third. The receiver retained only verified blocks. A renewed grant delivered a deliberately damaged block; the receiver discarded it and requested the same offset. The whole-file digest had to match before publishing to a new name. Received includes partial and damaged payloads, not headers. Time includes grants, refusal checks, reconnects, verification and viewer status updates. The separate 64 MiB case used generated host bytes, not Bay or a desktop client.",
            ),
        ],
        "images": images,
        "limits": [
            "One Linux host, a separate provider process and real TCP sockets on isolated loopback. No second machine, WAN, packet loss model, encryption, tunnel or remote identity. Delay was injected by the kernel; the provider scripted completion order, interruption and corruption.",
            "Bay ran a real offline Process Draft, not a VM. The trusted host adapter downloaded the stopped Draft in full under its 8 MiB frame limit. The network service never queried a running guest. No user projects, credentials or inference.",
            "The shared Python controller issued scripted grants, pinned the revision and filtered stale replies. The five clients displayed bounded rows and returned key commands. There was no native approval dialog, and view access does not prevent copying visible rows.",
            "One short run per client and display path on a shared host. XWayland used a private accelerated Weston compositor; Xvfb used software rendering. Forced X11 width changes are not toolkit-specific reflow tests. No receiver crash, power failure, disk-full recovery or physical frame timing was measured.",
            "Reproduction requires Linux user and network namespaces, iproute2 with netem, a delegated cgroup and the Rust Bay Process Draft prerequisites. TRIAL_BAY defaults to ../bay/target/release/bay. Prepare the private Weston socket, Electron, Cargo target directory and lavapipe ICD before sourcing the selection build script.",
        ],
        "commands": "source lab/desktop/next/selection/build.sh\nbash lab/desktop/next/remote/run.sh NEW_OUTPUT_DIR",
    }
    data["host_transfer"] = scale
    for name, contents in (("results", data), ("report", report)):
        (out / f"{name}.json").write_text(
            json.dumps(contents, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
