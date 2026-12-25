"""Summarize the scheduling experiment without treating a key echo as paint."""

from bisect import bisect_right
from collections import defaultdict
from math import ceil
from statistics import median

from matrix.report import NAMES

LABEL = {
    "motion": "120 · no keys",
    "full": "120 · full",
    "step": "120 · stepped",
    "cap": "30 · queued",
    "urgent": "30 · urgent",
    "draft": "Draft only",
    "route": "120 · route only",
    "replay": "120 · replay",
    "half": "60 · queued",
    "bypass": "60 · urgent",
}


def percentile(values, p=95):
    return sorted(values)[ceil(len(values) * p / 100) - 1]


def ms(values, p=50):
    return f"{percentile(values, p) / 1000:.1f}" if values else "—"


def pair(values):
    return f"{ms(values)} / {ms(values, 95)}" if values else "—"


def measure(text, trials):
    out = defaultdict(list)
    for t in trials:
        changes, writes = t["changes"], t["writes"]
        start = 672 if t["reverse"] else 448
        sign = -1 if t["reverse"] else 1
        out["cpu"].append(t["cpu_ms"])
        out["blocked"].append(sum(not n for *_, n in writes))
        out["unknown"].append(sum(None in sample for sample in changes))
        out["poll"].append(t["polls"][2])
        out["poll_max"].append(t["polls"][3])
        out["tree"].append(t["tree_changed"])
        out["bytes"].append(sum(n for *_, n in writes))
        sent_width, sent_id, sent_prefix = {}, {}, {}
        width_schedule, id_schedule = {}, {}
        for due, at, marker, width, length, n in writes:
            if due is not None:
                out["issue"].append(at - due)
                id_schedule[marker] = due
                if width != start:
                    width_schedule.setdefault(width, due)
            if n:
                sent_width.setdefault(width, at)
                sent_id.setdefault(marker, at)
                sent_prefix.setdefault(length, at)
        seen_width, seen_id, seen_prefix = {}, {}, {}
        previous = start
        reversals = 0
        for stamp, marker, length, width in changes:
            if width is not None:
                reversals += (width - previous) * sign < 0
                previous = width
            for value, sent, seen in (
                (width, sent_width, seen_width),
                (marker, sent_id, seen_id),
                (length, sent_prefix, seen_prefix),
            ):
                if value in sent and stamp >= sent[value]:
                    seen.setdefault(value, stamp)
        out["backwards"].append(reversals)
        for name, schedule, sent, seen in (
            ("width", width_schedule, sent_width, seen_width),
            ("id", id_schedule, sent_id, seen_id),
        ):
            out[name + "_total"].append(len(schedule))
            for value, due in schedule.items():
                if value in seen:
                    out[name].append(seen[value] - sent[value])
                    out[name + "_age"].append(seen[value] - due)
                    if name == "width" and t["arm"] == "route":
                        phase = min(3, max(1, bisect_right(t["presses"], due)))
                        out[f"phase{phase}"].append(seen[value] - sent[value])
        if width_schedule:
            # Last sampled position strictly before each 120 Hz deadline,
            # compared to the same continuous target even under the cap.
            index, observed = 0, start
            for slot in range(1, 121):
                while (
                    index < len(changes) and changes[index][0] * 120 < slot * 1_000_000
                ):
                    observed = changes[index][3]
                    index += 1
                if observed is not None:
                    out["error"].append(
                        abs(observed - (start + sign * round(224 * slot / 120)))
                    )
        echoes = t["echoes"]
        returned = "".join(key for _, key in echoes)
        out["bad_sequence"].append(returned != text[: len(t["presses"])])
        out["count"].append(len(t["presses"]))
        for i, press in enumerate(t["presses"]):
            if i >= len(echoes) or returned[i] != text[i] or echoes[i][0] < press:
                continue
            echo = echoes[i][0]
            out["echo"].append(echo - press)
            length = i + 1
            if returned[:length] != text[:length] or length not in sent_prefix:
                continue
            sent = sent_prefix[length]
            if sent < echo:
                continue
            out["queue"].append(sent - echo)
            if length in seen_prefix:
                out["prefix"].append(seen_prefix[length] - press)
                out["paint"].append(seen_prefix[length] - sent)
    return out


def summarize(batch):
    result = {}
    for r in batch["runs"]:
        by_arm = defaultdict(list)
        for t in r["trials"]:
            by_arm[t["arm"]].append(t)
        result[r["client"]] = {
            arm: measure(batch["text"], trials) for arm, trials in by_arm.items()
        }
    return result


def motion(stats):
    total = sum(stats["width_total"])
    if not total:
        return "—"
    early = sum(age * 120 < 1_000_000 for age in stats["width_age"])
    return f"{early} / {total - len(stats['width'])}"


def key_cell(stats):
    unseen = sum(stats["count"]) - len(stats["prefix"])
    label = pair(stats["prefix"])
    return f"{label} · {unseen} unseen" if unseen else label


def detail_row(name, arm, stats):
    seen = len(stats["width"])
    ids = len(stats["id"])
    return [
        NAMES[name],
        LABEL[arm],
        f"{len(stats['echo'])} / {sum(stats['count'])}",
        ms(stats["echo"]),
        ms(stats["queue"]),
        ms(stats["paint"]),
        key_cell(stats),
        f"{seen} / {sum(stats['width_total'])}",
        pair(stats["width"]),
        f"{ids} / {sum(stats['id_total'])}",
        round(median(stats["cpu"])),
    ]


def diagnostics(batch):
    lines = []
    for row in batch["runs"]:
        if "failure" in row:
            lines.append(f"{row['client']}: {row['failure']}")
        for t in row["trials"]:
            s = measure(batch["text"], [t])
            count = sum(s["width_total"])
            late = sum(age * 120 >= 1_000_000 for age in s["width_age"])
            lines.append(
                f"{row['client']:9} {'B' if t['reverse'] else 'A'} {t['arm']:7} {count:3} {late:3} {count - len(s['width']):3} {len(s['id']):3} {len(s['echo']):2} {len(s['prefix']):2} {sum(s['blocked']):2} {sum(s['unknown']):3} {sum(s['backwards']):2} {ms(s['issue'], 95):>5} {ms(s['poll']):>4} {ms(s['poll_max']):>5} {sum(s['bytes']):6} {t['cpu_ms']:4} {'*' if t['tree_changed'] else ''}"
            )
    return "\n".join(lines)


def section(data, table, bullets, details):
    main = summarize(data)
    focus = summarize(data["focus"]) if "focus" in data else {}
    complete = {
        name: arms
        for name, arms in main.items()
        if all(
            arm in arms and len(arms[arm]["cpu"]) == 2
            for arm in ("motion", "full", "step", "cap", "urgent", "draft")
        )
    }
    keys = ("draft", "full", "step", "cap", "urgent")
    expected = len(data["text"]) * 2
    comparable = [
        arms
        for arms in complete.values()
        if all(len(arms[a]["prefix"]) == expected for a in ("full", "urgent"))
    ]
    better = sum(
        percentile(a["urgent"]["prefix"], 50) < percentile(a["full"]["prefix"], 50)
        for a in comparable
    )
    recovered = sum(len(a["urgent"]["prefix"]) for a in complete.values())
    queued_slower = sum(
        percentile(a["cap"]["prefix"], 50) > percentile(a["full"]["prefix"], 50)
        for a in comparable
        if len(a["cap"]["prefix"]) == expected
    )
    parts = [
        "<h3>What should a divider drag wait for?</h3>",
        (
            "<p><strong>Give the composer its own dispatch opportunity.</strong> With the divider capped at 30 updates/s and each echo published immediately, "
            f"{better} of {len(comparable)} desks with complete paired key traces had lower median key-to-prefix time than under continuous 120/s motion. "
            f"We observed {recovered} of {len(complete) * expected} expected prefixes in this urgent arm. On {queued_slower} desks, applying the same cap but leaving keys queued until the next tick was slower than continuous updates. "
            "This trades smoothness for responsiveness: the cap omits three of every four requested positions by design. It does not deliver 120 Hz motion.</p>"
        ),
        (
            "<p>Two native transcripts and a frozen Vim grid, no guest textures. Every scheduled write supplies the entire model. "
            "The full arm moves the split and updates a unique terminal row ID at 120/s. Stepped keeps those 120 writes and IDs but changes width only every fourth slot. "
            "Queued removes the three intervening writes entirely. All three include returned letters on the next scheduled write. "
            "Urgent keeps the 30/s geometry schedule and also sends the current model with the new draft as soon as the echo arrives. Draft only does that without any motion or ID changes.</p>"
        ),
        "<h3>Key-down → exact draft pixels · p50 / p95 ms</h3>",
        f"<p>{expected} XTest presses per cell. Missing intermediate prefixes have no latency and are called out separately. With {expected} observations the nearest-rank p95 is the maximum. A matching pipe echo alone earns no credit.</p>",
        table(
            ["Desk", "Draft only", "Full 120", "Stepped 120", "Queued 30", "Urgent 30"],
            [
                [
                    NAMES[name],
                    *(key_cell(arms[a]) if a in arms else "failed" for a in keys),
                ]
                for name, arms in main.items()
            ],
        ),
        "<h3>Did the divider keep up?</h3>",
        (
            "<p>Cells show <strong>on time / unseen</strong> distinct positions. Subtract both from the column total for observed but late. All arms get the same 8.33 ms deadline from the scheduled slot, not a softer deadline at 30/s. "
            "The first column repeats continuous motion without keys. Error is the p95 position difference in pixels at all 240 continuous deadlines, using the last sample before each, so even a perfect 30/s cap pays for its holds.</p>"
        ),
    ]
    positions = ("motion", "full", "step", "cap", "urgent")
    rows = []
    for name, arms in main.items():
        errors = " / ".join(
            str(percentile(arms[a]["error"])) if a in arms and arms[a]["error"] else "—"
            for a in ("full", "step", "urgent")
        )
        rows.append(
            [
                NAMES[name],
                *(motion(arms[a]) if a in arms else "failed" for a in positions),
                errors,
            ]
        )
    parts.append(
        table(
            [
                "Desk",
                "No keys · 240",
                "Full · 240",
                "Stepped · 60",
                "Queued · 60",
                "Urgent · 60",
                "Error: full / step / urgent",
            ],
            rows,
        )
    )
    parts.append("<h3>Separate event handling from the cost of a changing draft</h3>")
    if all(k in complete for k in ("rune", "iced")):
        rune, iced = complete["rune"], complete["iced"]
        parts.append(
            bullets(
                [
                    f"Rune: without keys, {motion(rune['motion'])} on time / unseen. With keys, {motion(rune['full'])}. Median echo went from {ms(rune['draft']['echo'])} ms with a stationary draft to {ms(rune['full']['echo'])} ms under motion. Holding the width for four writes left median key-to-prefix at {ms(rune['step']['prefix'])} ms; skipping those redundant layouts and publishing on echo gave {ms(rune['urgent']['prefix'])} ms.",
                    f"Iced: {len(iced['motion']['width'])} of 240 widths observed even without keys; {len(iced['full']['width'])} with keys. Holding the layout while still sending all 240 IDs raised observed IDs from {len(iced['full']['id'])} to {len(iced['step']['id'])} and moved median key-to-prefix from {ms(iced['full']['prefix'])} to {ms(iced['step']['prefix'])} ms. The urgent path took {ms(iced['urgent']['prefix'])} ms for typing but {ms(iced['urgent']['width'])} ms from write to divider. That separates cheap draft updates from slower geometry changes.",
                ]
            )
        )
    if focus:
        parts.append(
            "<p>Second private seat, fresh processes. <strong>Route only</strong> still presses and releases the real test keys and reads their echoes, but never puts them in the model. <strong>Replay</strong> does the opposite: no key events, just the exact draft lengths from the first full pass in each direction at the original slot IDs. A fresh no-key control and full trial bracket the comparison. Also tested a smaller reduction to 60/s, with and without immediate draft dispatch.</p>"
        )
        focused_rows = []
        for name, arms in focus.items():
            for arm in ("motion", "route", "replay", "full", "half", "bypass"):
                if arm in arms:
                    s = arms[arm]
                    focused_rows.append(
                        [
                            NAMES[name],
                            LABEL[arm],
                            sum(s["width_total"]),
                            motion(s),
                            pair(s["width"]),
                            len(s["echo"]),
                            ms(s["echo"]),
                            key_cell(s) if arm in ("full", "half", "bypass") else "—",
                            round(median(s["cpu"])),
                        ]
                    )
        parts.append(
            table(
                [
                    "Desk",
                    "Second seat",
                    "Widths",
                    "On time / unseen",
                    "Write → width ms",
                    "Echoes",
                    "Echo ms",
                    "Key → draft ms",
                    "CPU ms",
                ],
                focused_rows,
            )
        )
        if all(
            k in focus
            and {"route", "replay", "bypass", "full", "motion"} <= focus[k].keys()
            for k in ("rune", "iced")
        ):
            r, i = focus["rune"], focus["iced"]
            parts.append(
                bullets(
                    [
                        f"Rune’s delay followed input handling, not the changing draft content. Route-only motion saw {motion(r['route'])} on time / unseen versus {motion(r['replay'])} on replay. Median write-to-width rose in steps: {ms(r['route']['phase1'])} ms for slots before the second key-down, {ms(r['route']['phase2'])} ms between the second and third, {ms(r['route']['phase3'])} ms thereafter. This looks like work accumulating at the input/render boundary, not dropped widths. It does not identify a particular queue.",
                        f"For Rune, even a 60/s cap with urgent draft updates preserved {len(r['bypass']['width'])} of 120 positions at {ms(r['bypass']['width'])} ms median write-to-width and {ms(r['bypass']['prefix'])} ms key-to-prefix. This is a smaller motion compromise than 30/s.",
                        f"Iced already used about {round(median(i['motion']['cpu']))} host CPU ms per no-key sweep and missed the 8.33 ms target without either key handling or draft changes. At 60/s urgent its median key-to-prefix was still {ms(i['bypass']['prefix'])} ms. Test less frequent layout or a cheap drag preview here; do not infer that rerouting keys alone fixes the motion path. The two seats could have different load, so compare controls within each seat.",
                    ]
                )
            )
    parts.append("<h3>Where the time went</h3>")
    parts.append(
        "<p>For each original Rune and Iced run: correct echoes / presses, median press → echo, echo → first write carrying this prefix, and that write → sampled prefix. Medians are separate distributions; do not add them. Write → width uses the actual divider, not a terminal marker. IDs and widths are counted independently. CPU is the median summed host-tree user + system ms per trial, not GPU time.</p>"
    )
    parts.append(
        table(
            [
                "Desk",
                "Policy",
                "Echoes",
                "Echo ms",
                "Wait ms",
                "Paint ms",
                "Key → draft ms",
                "Widths",
                "Write → width ms",
                "IDs",
                "CPU ms",
            ],
            [
                detail_row(name, a, main[name][a])
                for name in ("rune", "iced")
                if name in main
                for a in ("motion", "full", "step", "cap", "urgent", "draft")
                if a in main[name]
            ],
        )
    )
    batches = [data] + ([data["focus"]] if focus else [])
    trials = [t for b in batches for row in b["runs"] for t in row["trials"]]
    if trials:
        polls = [t["polls"] for t in trials]
        stats = measure(data["text"], trials)
        parts.append(
            bullets(
                [
                    f"Private 1344 × 900 Weston GL → Xwayland glamor. {data['seat']['gl']}. Weston advertised {data['seat']['weston_hz']:g} Hz; a separate Wayland presentation client saw median {median(data['seat']['feedback_us']) / 1000:.2f} ms between feedback reports. XRandR advertised {data['seat']['randr_hz']} Hz. These are root-pixel observations, not physical scanout, toolkit frame callbacks or a guaranteed display cadence.",
                    f"One warm calibrated process per desk per seat. One second per arm plus 150 ms observation tail. A sweeps 448 → 672 px, B reverses both direction and policy order. Starting policy rotates by client. Keys: {data['text']}, starting at 51 ms every 113 ms, 20 ms hold, over the matrix key-command pipe. This tests structured drafts, not a native IME or a live terminal resize.",
                    f"Independent X connection, one 675 × 135 read every 2 ms. Exact RGB maps for the terminal ID halves and all draft prefixes use the pacing calibration. A unique green peak on a blank line at y=445 locates the divider, verified at three widths. Across {len(trials)} trials the median p95 poll gap was {median(p[2] for p in polls) / 1000:.2f} ms, worst gap {max(p[3] for p in polls) / 1000:.2f} ms. Brief states may go unseen; observations are upper bounds on first visibility, not proof of whole-frame presentation.",
                    f"Open-loop scheduling; {sum(stats['blocked'])} blocked atomic writes, {sum(stats['bad_sequence'])} unexpected echo sequences, {sum(stats['unknown'])} transitions with an undecoded component. Press time precedes XTest injection; write time precedes the syscall. CPU excludes the observer, compositor and processes absent at either endpoint; accounting is tick-granular. Shared hardware, short repeated runs and fixed input phase limit causal claims. No internal renderer trace was taken.",
                ]
            )
        )
    parts.append(
        details(
            "Per-pass evidence · scheduled writes, visible changes and sampling",
            "A outward, B return. N = requested distinct widths; late = seen after budget; — = unseen. IDs, echoes and exact key prefixes are separate counts. Bad = transitions with unknown pixels; rev = divider regressions. Send and poll p95 and maximum poll gap in ms. * = changed process tree.\n"
            "desk      dir arm       N late —  IDs  K  P blk bad rev send poll  max  bytes CPU\n"
            + "\n".join(
                f"Seat {i + 1}\n{diagnostics(b)}" for i, b in enumerate(batches)
            ),
        )
    )
    parts.append(
        details(
            "Reproduce the scheduling runs",
            """Use the unpacked release/, owner, chat/dist, sdk/bundle and TRIAL_ELECTRON from the matrix build environment. Put Java on PATH. Requires the pacing harness dependencies (Weston 15 headless GL + kiosk, wayland-info, weston-presentation-shm, Xwayland glamor, glxinfo, xauth, xdpyinfo, D-Bus, Python Xlib and Pillow) and psutil. Keep :761 free. Both output directories must be new and private.
S=lab/desktop/boundaries/scheduling
bash \"$S/run.sh\" \"$MATRIX_BUILD\" \"$PRIMARY\" rune iced egui slint gpui dioxus freya floem vizia electron qt gtk swing imgui tk
SCHEDULING_BASE=\"$PRIMARY/results.json\" bash \"$S/run.sh\" \"$MATRIX_BUILD\" \"$FOCUSED\" rune iced
The second results.json includes the first seat plus the focused runs. Keep all logs and private runtime files out of the report.""",
        )
    )
    return "".join(parts)
