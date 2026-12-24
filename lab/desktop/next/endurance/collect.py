"""Publish only measurements and reviewed fixture captures, never private logs."""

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
BACKENDS = {"gpu": "XWayland", "xvfb": "Xvfb"}
BUDGET = 100


def table(title, columns, rows, caption):
    return {
        "title": title,
        "columns": ["Client", "Display", *columns],
        "rows": rows,
        "caption": caption,
    }


def mid(values):
    return round(median(values), 1)


def span(values):
    return f"{min(values)}–{max(values)}"


def pair(a, b):
    return f"{a} / {b}"


def tail(values):
    return pair(mid(values), sorted(values)[ceil(0.95 * len(values)) - 1])


def delta(first, last, key):
    return round(last[key] - first[key], 1)


def gauge(samples, source):
    values = [s[source] for s in samples if s[source] is not None]
    return mid(values) if values else "Unavailable"


def ppt(samples):
    watts = [w[0] for s in samples for w in s["watts"] if len(w) == 1]
    return mid(watts) if watts else "Unavailable"


def collect(out):
    runs, images = {}, []
    idle, parked, demand, timings, memory, lifetime, telemetry = (
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    )
    durations, drains, histories, cpu_windows, memory_stalls = [], [], [], [], []
    n_keys = n_streaming = late_keys = late_headers = 0
    minima = []
    parked_ms = []
    check_ms = []
    stable = 0
    for backend, display in BACKENDS.items():
        rows = runs[backend] = {}
        observations = {}
        for app, label in LABELS.items():
            directory = out / f"{backend}-{app}"
            run = json.loads((directory / "results.json").read_text())
            requested = run["config"].pop("clients")
            assert run["backend"] == backend and requested == [app]
            for field in ("config", "sensors"):
                value = rows.setdefault(field, run[field])
                assert value == run[field]
            result = rows.setdefault("clients", {})[app] = run["clients"][app]
            spec = [label, display]
            durations.append(result["seconds"])
            controls = result["controls"]
            warm, epochs = result["baseline"], result["epochs"]
            active = [e["active"] for e in epochs]
            quiet, end, late = (
                controls["quiet"],
                result["end_quiet"],
                result["late_quiet"],
            )
            stream, hidden = result["stream_only"], result["park_stream"]
            histories.extend(e["history"] for e in epochs)
            drains.extend(e["drained_ms"] for e in [*epochs, stream, hidden])
            idle.append(
                [
                    *spec,
                    quiet["client_cpu"],
                    controls["matrix"]["client_cpu"],
                    controls["timer"]["client_cpu"],
                    controls["both"]["client_cpu"],
                    pair(end["client_cpu"], late["client_cpu"]),
                ]
            )
            timer = controls["park_timer"]
            parked.append(
                [
                    *spec,
                    controls["park_quiet"]["client_cpu"],
                    timer["client_cpu"],
                    pair(*(v[0] for v in timer["ticks"])),
                    pair(*(v[1] for v in timer["ticks"])),
                    timer["tick_seconds"],
                    pair(stream["client_cpu"], hidden["client_cpu"]),
                ]
            )
            cpu_windows.extend(active)
            demand.append(
                [
                    *spec,
                    warm["client_cpu"],
                    gauge(active, "client_cpu"),
                    gauge(active, "owner_cpu"),
                    gauge(active, "gfx_ms_per_s"),
                    span([e["drained_ms"] for e in epochs]),
                ]
            )
            base = [k["visible_ms"] for k in warm["keys"]]
            keys = [k for s in active for k in s["keys"]]
            inputs = [k["visible_ms"] for k in keys]
            recoveries = [r for e in epochs for _, r in e["park_recover_ms"]]
            observations[label] = (
                gauge(active, "client_cpu"),
                mid(inputs),
                mid(recoveries),
            )
            parked_ms.extend(p for e in epochs for p, _ in e["park_recover_ms"])
            check_ms.extend(e["both_drafts_ms"] for e in epochs)
            n_keys += len(keys)
            n_streaming += sum(k["streaming"] for k in keys)
            late_input = sum(t > BUDGET for t in inputs)
            late_recover = sum(t > BUDGET for t in recoveries)
            late_keys += late_input
            late_headers += late_recover
            timings.append(
                [
                    *spec,
                    mid(base),
                    tail(inputs),
                    max(inputs),
                    tail(recoveries),
                    max(recoveries),
                    pair(late_input, late_recover),
                ]
            )
            settled = [e["settled"]["client"] for e in epochs]
            first, last = settled[0], settled[-1]
            stable += (
                first["fds"] == last["fds"] and first["processes"] == last["processes"]
            )
            memory.append(
                [
                    *spec,
                    warm["client"]["pss"],
                    pair(first["pss"], last["pss"]),
                    max(s["pss"] for s in settled),
                    delta(first, last, "private_dirty"),
                    late["client"]["pss"],
                    late["owner"]["pss"],
                ]
            )
            lifetime.append(
                [
                    *spec,
                    pair(first["fds"], last["fds"]),
                    late["client"]["fds"],
                    pair(first["processes"], last["processes"]),
                    pair(late["owner"]["fds"], late["owner"]["processes"]),
                    pair(result["live_after_stop"], result["zombies"]),
                ]
            )
            cpu = [
                s["host_stall_pct"]["cpu"]
                for s in active
                if "cpu" in s["host_stall_pct"]
            ]
            memory_stalls.extend(
                s["host_stall_pct"]["memory"]
                for s in active
                if "memory" in s["host_stall_pct"]
            )
            telemetry.append(
                [
                    *spec,
                    result["seconds"],
                    span(cpu) if cpu else "Unavailable",
                    ppt([quiet]),
                    ppt(active),
                    ppt([late]),
                ]
            )
            if backend == "gpu" and app in ("gtk", "rune"):
                file = app + ".webp"
                shutil.copyfile(directory / file, out / file)
                images.append(
                    {
                        "file": file,
                        "caption": f"{label} · XWayland. First timed edit during a real shell stream. The coral block in Work changes with the note, independently of the two page counters and the terminal.",
                    }
                )
        lowest = []
        for index, unit in enumerate(("% CPU", " ms edit", " ms recovery")):
            best = min(r[index] for r in observations.values())
            names = " + ".join(
                name for name, r in observations.items() if r[index] == best
            )
            lowest.append(f"{names} ({best}{unit})")
        minima.append(f"{display}: " + ", ".join(lowest) + ".")
    cfg = runs["gpu"]["config"]
    assert cfg == runs["xvfb"]["config"]
    epochs, seconds, cycles = cfg["epochs"], cfg["seconds"], cfg["cycles"]
    n_runs = len(durations)
    n_recoveries = n_runs * epochs * cycles
    sensors = runs["gpu"]["sensors"]
    churn = sum(any(w["churn"]) for w in cpu_windows)
    host = (
        f"Memory stalls across loaded windows: {span(memory_stalls)}%."
        if memory_stalls
        else "Memory pressure unavailable."
    )
    power = (
        "No system battery (only a device supply) and no permission to read package or core energy. "
        if sensors["power_supply_scopes"] == ["Device"]
        and not any(sensors["energy_uj_readable"].values())
        else "See the raw data for power supply scopes and readable energy counters. "
    )
    buttons = json.loads((out / "buttons/results.json").read_text())["clients"]
    isolation = json.loads((out / "parking/results.json").read_text())["clients"]
    runs["controls"] = {"buttons_gpu": buttons, "parking_xvfb": isolation}
    hits, gated = [], []
    for app, label in LABELS.items():
        attempts = buttons[app]
        counts = []
        for mutation in ("replace", "update"):
            for location in ("text", "padding"):
                cell = [
                    r
                    for r in attempts
                    if r["mutation"] == mutation and r["location"] == location
                ]
                counts.append(f"{sum(r['clicks'] for r in cell)}/{len(cell)}")
        hits.append(
            [
                label,
                BACKENDS["gpu"],
                span([r["dom_ms"] for r in attempts]),
                sum(r["updates"] > 0 for r in attempts),
                *counts,
            ]
        )
        sample = isolation[app]
        first, _, last = sample["blocks"]
        gated.append(
            [
                label,
                BACKENDS["xvfb"],
                delta(first, last, "private_dirty"),
                delta(first, sample["quiet"], "private_dirty"),
                *(
                    sample[phase]["cpu"]
                    for phase in ("delivered", "withheld", "restored")
                ),
            ]
        )
    driver_ms = span([r["driver_ms"] for trials in buttons.values() for r in trials])
    repeats = []
    short = runs["controls"]["repeat_xvfb"] = {}
    for app in ("gtk", "gpui", "rune"):
        repeat = json.loads((out / f"repeat-{app}/results.json").read_text())
        short[app] = repeat["clients"][app]
        trials = [runs["xvfb"]["clients"][app], short[app]]
        comparisons = []
        for trial in trials:
            blocks = trial["epochs"]
            pressure = [
                b["active"]["host_stall_pct"]["cpu"]
                for b in blocks
                if "cpu" in b["active"]["host_stall_pct"]
            ]
            keys = [k["visible_ms"] for b in blocks for k in b["active"]["keys"]]
            comparisons.append(
                [
                    mid(pressure) if pressure else "Unavailable",
                    mid([b["active"]["client_cpu"] for b in blocks]),
                    mid(keys),
                    max(keys),
                    delta(
                        blocks[0]["settled"]["client"],
                        blocks[-1]["settled"]["client"],
                        "private_dirty",
                    ),
                ]
            )
        repeats.append(
            [LABELS[app], BACKENDS["xvfb"], *(pair(a, b) for a, b in zip(*comparisons))]
        )
    report = {
        "title": "Endurance · what keeps working when a workspace is parked?",
        "lead": (
            f"{n_runs} fresh workspaces, {epochs} timed stream blocks each. All {n_recoveries} rapid park and recovery pairs returned both browser headers. Both unsaved notes were checked after each block, not after every click. "
            f"{late_keys} of {n_keys} loaded edits and {late_headers} of {n_recoveries} recoveries exceeded {BUDGET} ms. Lowest observed medians by task: "
            + " ".join(minima)
            + f" These are short stress and rest windows ({span(durations)} s per workspace), not an overnight leak or battery test."
        ),
        "tables": [
            table(
                "Idle is not one workload · client CPU %",
                ["Quiet", "Matrix", "Timers", "Both", "End / later"],
                idle,
                f"Same workspace, no stream. Matrix animation alone first, then off; two local browser pages toggled from static to a 100 ms counter apiece, then Matrix added again. Each CPU window targets {cfg['idle']} s after a short settle. End and later are consecutive quiet windows after all loads, both effects off. The initial editor is Vim; the final view is a shell. Zero means no observed tick, not zero energy.",
            ),
            table(
                "Parking versus stopping the work",
                [
                    "Quiet %",
                    "Timers %",
                    "Callbacks W / R",
                    "Hidden W / R",
                    "Bracket s",
                    "Stream % open / parked",
                ],
                parked,
                "First two columns: parked desktop CPU with and without the timers, Matrix off. Work / Review callback counts come from checks bracketing the park, CPU sample and recovery; they include the brief visible edges. Hidden counts are the subset for which the page itself reported document.hidden. A hidden window is not necessarily a hidden document. Last pair: fresh PTY streams with no typing, timers or Matrix, first visible and then parked. The same owner reached the final line and shell prompt in both cases.",
            ),
            table(
                "A real PTY under the browser editor",
                ["Keys only %", "+ stream %", "Owner %", "GFX ms/s", "Drain ms"],
                demand,
                f"Median loaded window per client. Compare the same four edits per second with and without a {seconds} s, 600 line/s Python child (50 flushes/s) beneath the two live counters. Main CPU columns exclude the separate PTY owner tree. Owner includes the producer when present at both boundaries. Client DRM graphics engine time is summed over surviving IDs; unavailable is not zero. Drain: command to parsed shell prompt, loaded range. Including the visibility controls, {len(drains)} drains took {span(drains)} ms.",
            ),
            table(
                "When did the edit actually appear? · ms",
                [
                    "No stream",
                    "Loaded p50 / p95",
                    "Max",
                    "Recover p50 / p95",
                    "Max",
                    f">{BUDGET} edit / recover",
                ],
                timings,
                f"XTest x and Backspace alternate in Work. The guest changes a dedicated color marker on input. Poll that exact color on the X display, then verify the same document and expected draft via loopback. {n_streaming}/{n_keys} loaded probes still saw producer output without a completion marker after the response. No-stream median over {4 * seconds} probes; loaded and recovery p95 use nearest rank over {epochs * 4 * seconds} edits and {epochs * cycles} returns each. Recovery ends at a valid two-color header, not input readiness or physical scanout.",
            ),
            table(
                "Does memory return? · MiB",
                ["Warm PSS", "First / last", "High", "Δ dirty", "Final", "Owner"],
                memory,
                f"Warm: after 12,000 prefill lines and the no-stream edit block. First / last and high: client-tree PSS sampled 350 ms after checking both notes at the end of each {cycles}-cycle block; Δ private dirty compares those same endpoints. Retained terminal history ranged from {span(histories)} rows. Final and separate owner PSS follow the last quiet interval. Shared-page accounting, caches and delayed frees can all move PSS; this cannot establish a leak.",
            ),
            table(
                "Descriptors and descendants",
                [
                    "FD first / last",
                    "Final FD",
                    "Processes first / last",
                    "Owner FD / processes",
                    "Live / zombie",
                ],
                lifetime,
                f"{stable}/{n_runs} client trees had the same FD and process counts at the first and last settled snapshots. Process counts include the root. Owner is sampled at final quiet. After both roots close, check the last observed client and owner trees for live processes and zombies after a further 350 ms. This is not an exhaustive search for reparented helpers.",
            ),
            table(
                "Repeat the outliers · original / fresh run",
                [
                    "CPU stall %",
                    "Client CPU %",
                    "Edit p50 ms",
                    "Edit max ms",
                    "Δ dirty MiB",
                ],
                repeats,
                "GTK and GPUI saw the highest host CPU pressure in the original software pass. Rune had the largest rise in settled private dirty memory. Each got another fresh profile and three two-second streams with eight cycles per block. Compare medians across loaded windows, edit medians and maxima, and the first-to-last settled change. Pressure is observed, not controlled; a different window is not a causal test of contention. Repeats are separate from the totals above.",
            ),
            table(
                "Isolate parking and the cost of delivering hidden grids",
                ["Δ dirty", "After rest", "Delivered %", "Withheld %", "Restored %"],
                gated,
                "Fresh software runs, no Matrix, page timers or typing. First, three blocks of eight park cycles over static Vim. Private dirty MiB relative to block 1: after block 3 and after two more quiet seconds. Then park the shell. In three one-second bursts the owner still parsed 600 lines each. During the middle burst only, the driver withheld grids from the desktop, restoring a snapshot afterward. CPU over the first 0.9 s isolates the cost of receiving updates, not the child or parser. This is an experimental host intervention, not automatic throttling.",
            ),
            table(
                "Why did a moving timer button miss a click?",
                [
                    "DOM hold ms",
                    "Ticked / 16",
                    "Replace: text",
                    "Padding",
                    "Update: text",
                    "Padding",
                ],
                hits,
                f"An initial GTK timer-stop click over changing text produced no response. The completed GTK run used the button padding. Fresh controls: XTest held for {driver_ms} ms across down/up, and both handlers ran. DOM hold is the browser-time range between handlers. Ticked counts holds with an intervening 100 ms update. Replace swaps the button text node; update edits the same node. Both treatments used both panes. Cells count DOM clicks, not just releases. A compressed hold cannot establish behavior across a timer tick.",
            ),
            table(
                "Host contention and the available power sensor",
                ["Run s", "CPU stall %", "Quiet W", "Loaded W", "Final W"],
                telemetry,
                f"Linux CPU pressure: fraction of time at least one task anywhere on the shared host waited for CPU; range across loaded blocks. {host} "
                + power
                + "Watts are the median of 4 Hz readings of the AMDGPU PPT average sensor, not client power. This shared device also served other workloads. No battery-life conversion or energy winner.",
            ),
        ],
        "images": images,
        "limits": [
            "One pass per path, reverse client order on software. Private 1344 × 900 XWayland on accelerated headless Weston versus software Xvfb with lavapipe available. Other studies and some follow-up controls ran concurrently on this shared host. No physical display, thermal steady state, suspend or overnight run.",
            f"CPU is per process tree, 100% per logical core, based on {sensors['ticks_per_second']} Hz ticks for PIDs present at both ends. {churn}/{len(cpu_windows)} loaded samples changed client or owner membership. Sampling targets 100 ms before producer exit; raw data records actual intervals. Excludes the Python driver, display server, compositor and loopback server. A single screen grab followed the first loaded edit per workspace.",
            f"Rapid parking took {span(parked_ms)} ms to lose the header. After the last return of each block, both scripted note checks and replies took {span(check_ms)} ms together. This includes deliberate pointer delays, not just browser processing.",
            "Real Vim, shell and local Codex CLI; the Codex input remained unsent. Only the local fixture changed color and counted callbacks. Repeated blocks reuse the same clients and cannot supply independent confidence intervals. The latency threshold is diagnostic, not a release criterion.",
            "For a longer deployment test, increase the bounded counts. For example --epochs 120 --seconds 30 --cycles 8 --idle 10 requests 3,600 seconds of mixed streaming per client and display plus setup, controls and recovery. Use a dedicated host with comparable telemetry. That configuration was not run here.",
        ],
        "commands": "bash lab/desktop/next/endurance/run.sh NEW_OUTPUT_DIR",
    }
    for name, value in (("results", runs), ("report", report)):
        (out / f"{name}.json").write_text(
            json.dumps(value, indent=2, ensure_ascii=False) + "\n"
        )


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
