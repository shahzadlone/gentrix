"""Summarise the complete pressure trial, not the fastest sample."""

from math import ceil
from statistics import median

NAMES = {"qt": "Qt Quick", "electron": "Electron", "rune": "Rune + CEF"}


def summarize(data):
    length = data["seconds"]
    assert length == 30 and data["backend"] in ("xvfb", "gpu")
    assert [r["ptys"] for r in data["idle"]] == [1, 10, 100]
    assert [r["client"] for r in data["clients"]] == list(NAMES)
    memory = []
    timing = []
    wake = []
    pressure = []
    repeat = []
    for r in data["clients"]:
        label = NAMES[r["client"]]
        samples = r["samples"]
        assert len(samples) == length and len(r["keys_ms"]) == length * 2
        assert len(r["recover_ms"]) == 4 and len(r["history"]) == 3 and min(r["history"]) >= 9900
        assert [stage["cycles"] for stage in r["cycles"]] == [1, 10, 25, 50, 75, 100]
        assert all(x["pss"] > 0 and x["owners"] > 0 for x in samples)
        assert all(len(docs) == 2 for docs in r["after_park"]) and len(r["after_park"]) == 4

        def mid(key, samples=samples):
            return round(median(x[key] for x in samples), 1)

        def percentile(times, p):
            return sorted(times)[ceil(len(times) * p / 100) - 1]

        echo, pixels = zip(*r["keys_ms"], strict=True)
        memory.append(
            [
                label,
                r["single"]["pss"],
                r["four"]["pss"],
                mid("pss"),
                max(x["pss"] for x in samples),
                mid("owners"),
                r["parked"]["pss"],
            ]
        )
        timing.append(
            [
                label,
                percentile(echo, 50),
                percentile(echo, 95),
                *[percentile(pixels, p) for p in (50, 95, 99)],
                max(pixels),
            ]
        )
        pressure.append(
            [
                label,
                mid("client_cpu"),
                mid("owner_cpu"),
                r["parked"]["cpu"],
                mid("private_dirty"),
                max(x["fds"] for x in samples),
            ]
        )
        ticks = [
            sum(
                end[i] - start[i]
                for pair1, pair2 in zip(r["before_park"], r["after_park"], strict=True)
                for start, end in zip(pair1, pair2, strict=True)
            )
            for i in (0, 1)
        ]
        wake.append(
            [
                label,
                round(median(r["recover_ms"]), 1),
                max(r["recover_ms"]),
                *ticks,
                r["live_after_stop"],
                r["zombies"],
            ]
        )
        repeat.append(
            [
                label,
                r["remaining"]["pss"],
                *[x["pss"] for x in r["cycles"] if x["cycles"] in (25, 50, 100)],
                r["after_cycles"]["pss"],
                r["after_cycles"]["fds"] - r["remaining"]["fds"],
            ]
        )

    def table(title, columns, rows, caption):
        return {
            "title": title,
            "columns": columns.split("|"),
            "rows": rows,
            "caption": caption,
            "numeric": True,
        }

    return {
        "title": "Four desks, one busy editor.",
        "lead": "Run four independent copies of each prototype together. Three shells stream 600 lines a second each. A fourth runs Vim. Four real Codex CLIs hold distinct unsent drafts while eight browser documents update on timers.",
        "tables": [
            table(
                "What stays resident?",
                "Client|One|Four|Busy p50|Busy peak|PTY trees|Parked",
                memory,
                "MiB of proportional resident memory (PSS). One and Four are desktop trees before output starts. PTY trees are separate: Rust owners, shells, Codex, Vim and writers under load. Busy peak is the largest one-second sample, not a continuous high-water mark.",
            ),
            table(
                "Foreground typing under pressure",
                "Client|Grid p50|Grid p95|Pixels p50|Pixels p95|Pixels p99|Worst",
                timing,
                "Milliseconds from each XTEST key to the exact expected Vim suffix in the parsed grid, then to a changed terminal capture. Nearest-rank, 60 keys per client. p99 is the maximum at this sample size. Polling and screen reads add latency; blinking can change a pixel too. Not a photon measurement or a direct-shell comparison.",
            ),
            table(
                "Cost while busy and parked",
                "Client|Client CPU|PTY CPU|Parked CPU|Private dirty|Peak FDs",
                pressure,
                "CPU % of one logical core, so 400% means four cores. Busy CPU and desktop private dirty MiB are medians. Parked CPU covers three seconds with Matrix still enabled and no stream writers. CPU sums the processes present at both ends, not short-lived helpers.",
            ),
            table(
                "Four recoveries per client",
                "Client|Median ms|Worst ms|All ticks|Hidden ticks|Live after exit|Zombies",
                wake,
                "From button press to a clean two-color header. Count all 100 ms timer callbacks between checks, including staggered transitions, and the subset with document.hidden true across eight pages. Electron continued ticking without reporting hidden. The final columns count previously sampled processes 350 ms after shutdown, not unobserved children.",
            ),
            table(
                "Repeated parking · one remaining desktop",
                "Client|Before|25|50|100|After|FD Δ",
                repeat,
                "Desktop PSS in MiB at cycle checkpoints and one second later. FDs compare after with before. Recheck the original page IDs, browser notes, CLI draft and last shell output. These are 100 real Park → Recover cycles per toolkit, not a desktop replacement or a memory-leak verdict.",
            ),
            table(
                "Separate scale test · idle shells only",
                "PTYs|Owners|PSS MiB|RSS sum|Private dirty|FDs|CPU %",
                [
                    [r[k] for k in ("ptys", "owners", "pss", "rss_sum", "private_dirty", "fds", "cpu")]
                    for r in data["idle"]
                ],
                "Each shell first prints 1,000 numbered lines. Fixed 114 × 12 grid, 10,000-line cap. The fixture owns a pair per process; at one shell the unused sibling exits and its owner retains the allocated slot until teardown. Idle CPU over one second, limited by kernel tick granularity. RSS double-counts shared pages.",
            ),
        ],
        "findings": [
            "On each backend the 24 original documents kept their identity, profile marker and unsaved text through the four-desk recovery. All 12 Codex composers retained their own draft. No model prompt was submitted.",
            "Each writer printed 18,000 lines, exceeding the scrollback budget. All 18 final sentinels reached the parser. The sentinel and history checks do not certify every intermediate presentation.",
            "The backend changes the ranking. Qt had the lowest median desktop CPU and PSS on accelerated XWayland but the highest on Xvfb. Rune’s screen check was fastest on both. These are prototype observations, not framework guarantees.",
            "The repeated recovery test ended with six more descriptors in the accelerated Electron process tree, zero net change in the other five runs. Recheck after longer idle periods before calling it a leak. No sampled processes survived shutdown.",
            "Parking is a continuity mechanism, not an eviction policy. Report the cost of keeping a browser alive separately from the cost of its terminal.",
        ],
        "limits": [
            "One 30-second run per client per backend, one foreground window, three covered. Runs are sequential and may overlap unrelated work. XWayland used an accelerated display; this does not attribute GPU work to every guest. No power, day-long drift or four views sharing one owner measured.",
            "Agent terminals are interactive but not generating replies. No model throughput, cloud cost or network capacity was measured. Writer processes count toward the PTY trees, not desktop PSS. Neither column includes the Python driver or X server.",
        ],
        "commands": '# Start the private Weston socket first (see the build instructions).\nfor kind in gpu xvfb; do\n  GENTRIX_BACKEND=$kind bash "$I/measure.sh" "$T/pressure-$kind" --load || exit 1\ndone\n# Inspect each results.json. Keep private.log and any failure captures private.',
        "sources": [],
        "images": [],
    }
