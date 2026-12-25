"""Collect the four private batches or render their self-contained evidence."""

import json
import sys
from html import escape
from itertools import chain, groupby, pairwise
from math import ceil
from pathlib import Path
from statistics import median

RATES = (60, 120)
ORDER = ((60, 1), (120, 1), (120, 2), (60, 2))


def quantiles(us):
    values = sorted(us)
    if values:
        return [values[ceil(len(values) * q / 100) - 1] for q in (50, 95)]


def measure(hz, text, trial):
    offsets = trial["send_offset_us"]
    assert len(offsets) == 2 * hz
    presses = trial["presses_us"]
    expected = text if trial["typing"] else ""
    assert len(presses) == len(expected)
    echo = "".join(key for _, key in trial["echoes"])
    received = {
        i: stamp
        for i, (stamp, key) in enumerate(trial["echoes"])
        if i < len(expected) and expected[i] == key and stamp >= presses[i]
    }
    seen, prefixes = {}, {}
    invalid = unknown = regressions = 0
    for stamp, marker, draft in trial["changes"]:
        if marker is None or draft is None:
            unknown += 1
        if (
            draft
            and draft <= len(presses)
            and echo[:draft] == expected[:draft]
            and draft - 1 in received
            and stamp >= received[draft - 1]
        ):
            prefixes.setdefault(draft - 1, stamp)
        if not marker:
            continue
        slot = marker - 1
        if (
            slot >= len(offsets)
            or offsets[slot] is None
            or stamp < slot * 1_000_000 // hz + offsets[slot]
        ):
            invalid += 1
            continue
        if seen and slot < next(reversed(seen)):
            regressions += 1
        seen.setdefault(slot, stamp)
    grades = "".join(
        "x"
        if slot not in seen
        else ("+" if seen[slot] * hz < (slot + 1) * 1_000_000 else "-")
        for slot in range(len(offsets))
    )
    series = {
        "gap": [b - a for a, b in pairwise(seen.values())],
        "paint": [t - i * 1_000_000 // hz - offsets[i] for i, t in seen.items()],
        "issue": [t for t in offsets if t is not None],
        "return": [t - presses[i] for i, t in received.items()],
        "draft": [t - presses[i] for i, t in prefixes.items()],
    }
    stats = {
        "seen": len(seen),
        "unseen": grades.count("x"),
        "late": grades.count("-"),
        "missed": grades.count("x") + grades.count("-"),
        "blocked": offsets.count(None),
        "exact_echo": echo == expected,
        "matched_keys": len(received),
        "exact_prefixes": len(prefixes),
        "unknown_transitions": unknown,
        "invalid_ids": invalid,
        "regressions": regressions,
        "p50_p95_us": {k: quantiles(v) for k, v in series.items()},
    }
    return stats, series, grades


def collect(out, pilot=None):
    batches = [
        json.loads((out / f"{rate}-{repeat}" / "batch.json").read_text())
        for rate, repeat in ORDER
    ]
    text = batches[0]["text"]
    clients = [r["client"] for r in batches[0]["runs"]]
    for batch, (hz, repeat) in zip(batches, ORDER):
        batch_text = batch.pop("text")
        assert (batch["target"], batch["repeat"], batch_text) == (hz, repeat, text)
        assert [r["client"] for r in batch["runs"]] == (
            clients if repeat == 1 else clients[::-1]
        )
        for run in batch["runs"]:
            for trial in run["trials"]:
                trial["metrics"] = measure(hz, text, trial)[0]
    result = {
        "text": text,
        "method": "Two seconds of open-loop IDs 1..2*target per trial. 200 ms observation tail. XTEST 51 + 113*i ms after start, hold 20 ms. Independent XGetImage, target poll 2 ms. All timestamps relative to monotonic trial start in microseconds.",
        "schema": "send_offset_us: pre-write stamp minus floor(slot*1e6/target), zero-based slots, null if pipe full. echoes: [read, key]. changes: [observed, high*16+low, exact draft prefix length], null for unknown pixels. polls: [count, median interval, p95 interval, max interval]. feedback_us: separate Wayland presentation client, nonzero p2p reports.",
        "metrics": "First sightings of valid sent IDs. missed = never observed + observed at or after next scheduled slot. p50_p95_us nearest ranks: gap between successive fresh IDs, paint write-to-ID, issue sender lateness, return XTest-to-correct positional echo, draft XTest-to-exact corresponding prefix. No cross-trial gaps. Null quantiles if no matches.",
        "batches": batches,
    }
    if pilot:
        result["prior"] = []
        for path in sorted(pilot.glob("*/batch.json")):
            batch = json.loads(path.read_text())
            result["prior"].append(
                {
                    "target": batch["target"],
                    "repeat": batch["repeat"],
                    "attempted": len(batch["runs"]),
                    "failures": {
                        r["client"]: r["failure"]
                        for r in batch["runs"]
                        if "failure" in r
                    },
                }
            )
    (out / "results.json").write_text(json.dumps(result, separators=(",", ":")) + "\n")


def timeline(clients, records, names):
    # Exact slot sequence rather than smoothed FPS. Group adjacent runs to
    # keep the inline SVG small even on clients with hundreds of green IDs.
    items = [
        f'<svg viewBox="0 0 1090 {len(clients) * 24 + 30}" role="img" aria-label="120 Hz typed update deadlines by client and pass" style="display:block;width:100%;font:14px monospace;fill:currentColor">'
    ]
    colors = {"+": "#3eae88", "-": "#dc9b36", "x": "#d35b70"}
    for i, client in enumerate(clients):
        y = 28 + 24 * i
        items.append(f'<text y="{y + 7}">{escape(names[client])}</text>')
        for r in (1, 2):
            key = (client, 120, True, r)
            line = y + 9 * (r - 1)
            if key not in records:
                items.append(
                    f'<text x="130" y="{line + 4}" font-size="9">missing</text>'
                )
                continue
            x = 130
            paths = {g: [] for g in colors}
            for grade, group in groupby(records[key][2]):
                length = 4 * sum(1 for _ in group)
                paths[grade].append(f"M{x} {line}h{length}")
                x += length
            for g, segments in paths.items():
                if segments:
                    items.append(
                        f'<path stroke="{colors[g]}" stroke-width="7" d="{"".join(segments)}"/>'
                    )
    for i in range(5):
        x = 130 + 240 * i
        anchor = "end" if i == 4 else "start"
        items.append(f'<text x="{x}" text-anchor="{anchor}" y="15">{i / 2:g} s</text>')
    return "".join(items) + "</svg>"


def pair(values):
    p = quantiles(values)
    return " / ".join(f"{x / 1000:.2f}" for x in p) if p else "—"


def section(data, table, bullets, details):
    from matrix.report import NAMES

    clients = [r["client"] for r in data["batches"][0]["runs"]]
    text = data["text"]
    records, failures, polls, diagnostic = {}, [], [], []
    clocks = []
    for batch in data["batches"]:
        hz, repeat, seat = batch["target"], batch["repeat"], batch["seat"]
        clocks.append(
            f"{hz} Hz pass {repeat}: wl_output {seat['weston_hz']:g} Hz, XRandR {seat['randr_hz']} Hz, "
            f"Wayland feedback median {median(seat['feedback_us']):g} µs ({len(seat['feedback_us'])} nonzero intervals)"
        )
        for run in batch["runs"]:
            name = run["client"]
            if "failure" in run:
                failures.append(f"{name}, {hz} Hz pass {repeat}: {run['failure']}")
            for trial in run["trials"]:
                key = (name, hz, trial["typing"], repeat)
                records[key] = measure(hz, text, trial)
                s = records[key][0]
                polls.append(trial["polls"])
                diagnostic.append(
                    f"{name:9} {hz:3} {repeat} {'type' if trial['typing'] else 'ctrl'} "
                    f"{s['seen']:3} {s['late']:3} {s['unseen']:3} {s['blocked']:2} "
                    f"{s['unknown_transitions']:3} {s['invalid_ids']:2} {s['regressions']:2} "
                    f"{(s['p50_p95_us']['issue'] or [None, '—'])[1]:5} {trial['polls'][2]:5} {trial['polls'][3]:6} "
                    f"{s['matched_keys']:2} {s['exact_prefixes']:2} {'exact' if s['exact_echo'] else 'wrong'}"
                )

    outputs = []
    for hz in RATES:
        metrics = [
            s
            for (_, rate, typed, _), (s, _, _) in records.items()
            if rate == hz and typed
        ]
        seen = sum(m["seen"] for m in metrics)
        total = len(metrics) * 2 * hz
        on_time = seen - sum(m["late"] for m in metrics)
        sender = pair(
            t
            for (_, rate, active, _), (_, series, _) in records.items()
            if rate == hz and active
            for t in series["issue"]
        )
        outputs.append(
            f"{hz} Hz: {seen:,} of {total:,} typed slots had a readable ID; {on_time:,} were observed before the next slot. Sender lateness p50 / p95: {sender} ms."
        )
    typed = [s for (_, _, active, _), (s, _, _) in records.items() if active]
    outputs.append(
        f"{sum(s['exact_echo'] for s in typed)} of {len(typed)} typing sequences came back exactly. "
        f"The sampler saw {sum(s['exact_prefixes'] for s in typed)} of {len(text) * len(typed)} individual draft prefixes."
    )
    modelines = sorted({b["seat"]["randr_hz"] for b in data["batches"]})
    result = [
        bullets(outputs + failures),
        (
            f"<p><strong>120 updates per second is not a 120 Hz display.</strong> Xwayland advertised "
            f"{' / '.join(map(str, modelines))} Hz through XRandR across both target rates. "
            "Weston’s separate Wayland output was set to match the producer at each rate. "
            "Clients need not follow the same clock.</p>"
        ),
        "<h3>Where the 120 Hz updates went</h3>",
        (
            "<p>Each client has two typing passes, first above second. Each stripe runs left to right for two seconds. "
            "Green: seen within one scheduled period. Amber: seen late. Rose: never sampled. "
            "A steady amber band can mean consistent throughput with a full frame of delay.</p>"
        ),
        timeline(clients, records, NAMES),
    ]
    result.append(
        "<p>These are X11 root pixels, not scanout. A missed deadline includes both an unseen ID and an ID first observed at or after the next scheduled slot. "
        "An unseen ID can reflect coalescing, backpressure or a sampling gap. Seen counts include a 200 ms drain; they are not FPS. "
        "Times show pooled p50 / p95 in milliseconds, using nearest ranks. Gap is between first sightings of distinct IDs within a pass. "
        "Write → ID starts immediately before the pipe write. Neither latency assigns a made-up duration to unseen IDs.</p>"
    )

    def trials(name, hz, typed):
        return [records.get((name, hz, typed, r)) for r in (1, 2)]

    def totals(group, key):
        return sum(t[0][key] for t in group if t) if any(group) else "—"

    def times(group, key):
        return pair(chain.from_iterable(t[1][key] for t in group if t))

    def sightings(group):
        return " + ".join(str(t[0]["seen"]) if t else "—" for t in group)

    for hz in RATES:
        rows = []
        for name in clients:
            a, b = trials(name, hz, True), trials(name, hz, False)
            rows.append(
                [
                    NAMES[name],
                    sightings(a),
                    totals(a, "unseen"),
                    totals(a, "missed"),
                    times(a, "gap"),
                    times(a, "paint"),
                    sightings(b),
                    totals(b, "missed"),
                    times(b, "gap"),
                ]
            )
        result.append(
            f"<h3>{hz} Hz · {hz * 2} updates per pass · {1000 / hz:.2f} ms budget</h3>"
        )
        result.append(
            table(
                [
                    "Client",
                    "Typed A + B",
                    "Unseen",
                    "Missed",
                    "Gap ms",
                    "Write → ID ms",
                    "Control A + B",
                    "Missed",
                    "Control gap ms",
                ],
                rows,
            )
        )
    # Pair within a pass, not across seats, and only compare complete pairs.
    paired = {}
    for name in clients:
        a, b = trials(name, 120, True), trials(name, 120, False)
        if all(a + b):
            paired[name] = tuple(x[0]["missed"] - y[0]["missed"] for x, y in zip(a, b))
    if paired:
        name = max(paired, key=lambda k: abs(sum(paired[k])))
        a, b = trials(name, 120, True), trials(name, 120, False)
        delta = " / ".join(f"{n:+d}" for n in paired[name])
        result.append(
            f"<p><strong>Largest paired difference at 120:</strong> {escape(NAMES[name])} had "
            f"{totals(a, 'missed')} missed deadlines while typing versus {totals(b, 'missed')} without keys "
            f"({delta} in passes A / B). We still saw {totals(a, 'seen')} typed IDs out of 480. "
            "The comparison includes both routing keys and repainting the draft. Phase relative to the virtual refresh and competing load can also change these counts.</p>"
        )
    result.append("<h3>Which keys came back, and when did the draft change?</h3>")
    result.append(
        f"<p>Two passes of <code>{escape(text)}</code> per rate. Echo counts match letters at their intended positions. "
        "Echo time ends at the host command pipe, independent of frame requests. The controller uses the actual returned text on the next scheduled update. "
        "Draft time ends at the first pixel match for that exact prefix in the left draft. Both start at XTest key-down submission. "
        "A skipped intermediate prefix gets no time even if a longer prefix later appears. This measures the matrix key route, not an IME or a native editor.</p>"
    )
    keys = []
    for name in clients:
        row = [NAMES[name]]
        for hz in RATES:
            a = trials(name, hz, True)
            row += [
                totals(a, "matched_keys"),
                times(a, "return"),
                totals(a, "exact_prefixes"),
                times(a, "draft"),
            ]
        keys.append(row)
    result.append(
        table(
            [
                "Client",
                *[
                    f"{label} · {hz}"
                    for hz in RATES
                    for label in (
                        f"Echo / {2 * len(text)}",
                        "Echo ms",
                        f"Draft / {2 * len(text)}",
                        "Draft ms",
                    )
                ],
            ],
            keys,
        )
    )
    first = data["batches"][0]["seat"]
    p95 = [p[2] / 1000 for p in polls]
    result.append("<h3>Separate clocks and controls</h3>")
    result.append(
        bullets(
            [
                f"Weston headless GL → Xwayland glamor, 1344 × 900. glxinfo: accelerated, {first['gl']}; {first['driver']}. This verifies the server path, not acceleration in every toolkit. Software painting and GPU upload can coexist.",
                "Weston was configured anew at each target. XRandR reports its virtual modeline; weston-presentation-shm measured a separate Wayland surface before launch, not the test windows. No physical display or input device was measured.",
                "One cold process per client per pass, calibrated before measurement. The same 448 → 672 → 448 px divider motion reflows structured native panes with or without typing. Other Vim rows come from a frozen PTY snapshot. This is not a live guest, shader or throughput test of image transport.",
                "Absolute open-loop deadlines, nonblocking writes, no redraw acknowledgements. XTest starts at 51 ms, then every 113 ms with 20 ms holds. The 60 / 120 / 120 / 60 order reverses clients on pass two and swaps typing and control order. Load was shared, not isolated; two repeats do not establish significance.",
                "A second X connection samples one 290 × 135 root rectangle. A two-part terminal row encodes IDs 1–240. Each half matches one of 16 calibrated RGB patches. Independent draft patches cover every prefix; mixed IDs are checked at different widths. Neither a header flash nor an echo proves a frame was visible.",
                f"Observer target: 2 ms. Across {len(polls)} trials the median trial p95 gap was {median(p95):.2f} ms; the largest individual gap was {max(p[3] for p in polls) / 1000:.2f} ms. Readback adds load and can delay detection, especially close to a deadline. The method does not establish atomic whole-pane presentation."
                if polls
                else "No completed observations.",
            ]
        )
    )
    result.append(
        details(
            "Seat measurements and per-pass diagnostics",
            "\n".join(
                clocks
                + [
                    "",
                    "Type = typing; ctrl = same animation without keys. Counts unless marked µs.",
                    "seen, late, unseen, pipe full, unknown RGB transitions, impossible IDs, regressions,",
                    "sender lateness p95 µs, poll p95 µs, max poll µs, correct echoes, exact prefixes, full input sequence",
                    "client     Hz A/B   seen late  — full unk id rg issue  poll    max  K  P sequence",
                    *diagnostic,
                ]
            ),
        )
    )
    if data.get("prior"):
        pilot = [
            "Excluded pilot; no timings pooled. The complete run requires Java on PATH for Swing, verifies stable draft and mixed-ID calibration pixels, and schedules the final key 254 ms before the end of the stream."
        ]
        for batch in data["prior"]:
            issues = "; ".join(
                f"{name}: {issue}" for name, issue in batch["failures"].items()
            )
            pilot.append(
                f"{batch['target']} Hz, {batch['attempted']} clients attempted: {issues or 'no recorded failures'}"
            )
        result.append(details("Excluded preflight attempts", "\n".join(pilot)))
    result.append(
        details(
            "Reproduce the pacing experiment",
            """Use the unpacked matrix release tree, owner and TRIAL_ELECTRON from the matrix build environment. Put java on PATH. Linux dependencies: Weston 15 headless GL + kiosk shell, wayland-info, weston-presentation-shm, Xwayland glamor, glxinfo, xauth, xdpyinfo, D-Bus, matrix Python/Xlib/Pillow and runtime dependencies. Leave display :752 free.

bash lab/desktop/composition/pacing/run.sh "$MATRIX_BUILD" "$NEW_PRIVATE_OUTPUT"

Optional trailing client IDs restrict the run. The four batch.json files retain raw observations. Recompute the joined, path-free results.json with:
python3 lab/desktop/composition/pacing/report.py "$NEW_PRIVATE_OUTPUT"

To retain setup failure counts from an excluded pilot, add its output directory as a second argument to report.py. Keep logs private.""",
        )
    )
    return "".join(result)


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
