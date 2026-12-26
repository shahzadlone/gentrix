"""Offline evidence for recovering two live Gents draft panes."""

from base64 import b64encode
from html import escape
from pathlib import Path
from statistics import median

from matrix.report import NAMES

ARMS = {"immediate": "Immediate", "guarded": "Fenced"}
CYCLES = {"resize": "Resize + edit", "same": "Edit only", "cold": "Cold restart"}

REPLAY = """# Linux matrix release tree M with chat/dist and sdk/bundle. As for resilience/budget:
# export TRIAL_ELECTRON, HISTORY_LAVAPIPE, TK_LIBRARY and any extracted prefixes
# on PATH, LD_LIBRARY_PATH, PYTHONPATH. Requires Xvfb, mcookie, xauth, xdpyinfo,
# D-Bus, fc-match, Pillow/WebP, psutil, Xlib, dbus-python, PyGObject and matrix runtimes.
# Use free :803 / :804 and a short private executable filesystem.
s=lab/desktop/assurance/freshness
r=$(mktemp -d)
bash "$s/run.sh" "$M" immediate "$r/immediate" & a=$!
bash "$s/run.sh" "$M" guarded "$r/guarded" & b=$!
wait "$a" && wait "$b"
bash "$s/run.sh" "$M" plain "$r/plain" egui qt tk & a=$!
bash "$s/run.sh" "$M" marker "$r/marker" tk qt egui & b=$!
wait "$a" && wait "$b"
python3 -B "$s/collect.py" "$r" "$r/results.json" --captures "$r/crops"
# --pilots optionally archives the original i0/g0/g1/i2/g2 development outputs.
# Keep raw scratch private. Only the exported JSON and selected fixture images travel."""


def wrong(sample):
    return any(p != "current" for p in sample["pixels"])


def visible(event):
    return next(s for s in event["samples"] if s["sent"])


def events(run):
    return [
        run["events"][f"{cycle}.{stage}"]
        for cycle in CYCLES
        for stage in ("return", "x", "y")
    ]


def metric(data, name):
    immediate = data["immediate"][name]
    guarded = data["guarded"][name]
    if any(r["stage"] != "complete" for r in (immediate, guarded)):
        return "Interrupted", "Incomplete return or edit; inspect the run record.", True
    bad = sum(wrong(visible(e)) for e in events(immediate))
    checks = events(guarded)
    stale = sum(wrong(visible(e)) for e in checks)
    cold = guarded["events"]["cold.return"]["current"]
    return (
        f"{9 - stale}/9 current",
        f"Fenced returns + edits · cold {cold:.0f} ms · immediate {bad}/9 wrong first images",
        bool(stale or bad),
    )


def figure(stem, caption, width=1120):
    raw = Path(__file__).with_name(stem + ".webp").read_bytes()
    uri = b64encode(raw).decode("ascii")
    text = escape(caption)
    return f'<figure style="margin:0"><img loading="lazy" width="{width}" style="max-width:100%;height:auto" src="data:image/webp;base64,{uri}" alt="{text}"><figcaption>{text}</figcaption></figure>'


def med(values):
    return f"{median(values):.0f}"


def section(data, table, bullets, details):
    primary = [r for arm in ARMS for r in data[arm].values()]
    timings = []
    controls = []
    firsts = []
    for arm, label in ARMS.items():
        runs = list(data[arm].values())
        for cycle, story in CYCLES.items():
            returns = [r["events"][cycle + ".return"] for r in runs]
            inputs = [r["events"][cycle + ".x"] for r in runs]
            timings.append(
                [
                    label,
                    story,
                    sum(wrong(visible(e)) for e in returns),
                    sum(not s["sent"] for e in returns for s in e["samples"]),
                    med(visible(e)["visible"] for e in returns),
                    med(e["current"] for e in returns),
                    med(e["from_return"] for e in inputs),
                    med(r["events"][cycle + ".y"]["from_return"] for r in runs),
                ]
            )
        for stage, group in [
            ("Seed", [r["events"]["seed"] for r in runs]),
            ("Return", [e for r in runs for e in events(r)[::3]]),
            ("Input", [e for r in runs for i, e in enumerate(events(r)) if i % 3]),
        ]:
            initial = [e["samples"][0] for e in group]
            firsts.append(
                [
                    label,
                    stage,
                    len(group),
                    sum("blank" in s["pixels"] for s in initial),
                    sum("draft" in s["pixels"] for s in initial),
                    sum("body" in s["pixels"] for s in initial),
                    sum(not wrong(s) and not all(s["tags"]) for s in initial),
                    sum(wrong(visible(e)) for e in group),
                ]
            )
        for suffix, title in [
            ("late", "Earlier draft"),
            ("old_process", "Earlier process"),
        ]:
            first = [
                event["samples"][0]
                for run in runs
                for key, event in run["events"].items()
                if key.endswith("." + suffix)
            ]
            controls.append(
                [
                    label,
                    title,
                    len(first),
                    sum(wrong(s) for s in first),
                    sum(not all(s["tags"]) for s in first),
                    sum(s["sent"] for s in first),
                ]
            )
    clients = []
    for name, label in NAMES.items():
        pair = [data[arm][name] for arm in ARMS]
        counts = [sum(wrong(visible(e)) for e in events(r)) for r in pair]
        times = [
            " / ".join(f"{r['events'][cycle + '.return']['current']:.0f}" for r in pair)
            for cycle in CYCLES
        ]
        inputs = [e for i, e in enumerate(events(pair[1])) if i % 3]
        clients.append(
            [
                label,
                " / ".join(map(str, counts)),
                *times,
                med(e["current"] for e in inputs),
            ]
        )
    supplied = [
        s
        for r in primary
        for e in r["events"].values()
        for s in e["samples"]
        if s["sent"]
    ]
    direct = [visible(e) for r in data["immediate"].values() for e in events(r)]
    fenced = [visible(e) for r in data["guarded"].values() for e in events(r)]
    plain = [r["events"] for r in data["plain"].values()]
    markers = [e for r in data["marker"].values() for e in events(r)]
    torn = [r["controls"][cycle][2] for r in primary for cycle in CYCLES]
    first_inputs = [
        r["events"][f"{cycle}.{key}"]
        for r in primary
        for cycle in CYCLES
        for key in "xy"
    ]
    calibrations = [entry for group in data["refs"].values() for entry in group]
    early = sum("error" in r for r in data.get("pilots", {}).values())
    return "".join(
        (
            "<h3>Two drafts, one decision to show them</h3>",
            f"<p><strong>{sum(wrong(s) for s in direct)} of {len(direct)} immediate first images had incorrect content; {sum(wrong(s) for s in fenced)} of {len(fenced)} fenced images did.</strong> Count a pair once after each return and each edit. The shared offscreen path could deliver a correctly sized bitmap of the old layout with both earlier drafts, even after the pages confirmed the new text. Do not enable typing on that acknowledgment alone.</p>",
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:1em">',
            figure(
                "queued",
                "egui · Immediate resize return. Still ridge / valley. The right button is clipped, the left pane too narrow.",
            ),
            figure(
                "guarded",
                "egui · Fenced resize return. Both 560 px panes fit; ridgea / valleyb include the hidden edits.",
            ),
            figure(
                "edited",
                "egui · Fenced, after native x on the left and y on the right. The bottom strips are fixture witnesses.",
            ),
            "</div>",
            "<h3>How long before it is safe to type?</h3><p>Fifteen attempts per row. Wrong = incorrect content in the first displayed pair, held = rejected candidate pairs. Medians in ms from return to first display, to verified current display, then through the first and second verified edits. Two different clocks matter: a correct-looking preview can lack evidence of a live renderer.</p>",
            table(
                [
                    "Policy",
                    "Return",
                    "Wrong",
                    "Held",
                    "First ms",
                    "Verified ms",
                    "Through x",
                    "Through y",
                ],
                timings,
            ),
            bullets(
                [
                    "Start at 496 / 624. Park both SDK writers, remove the guest images and check that a native q goes no further. While the presenter stays parked, reclaim both writers, insert a / b through the live pages at 560 / 560, queue their first pair and detach again. Recover the writers, then offer those pixels. The second park adds c / d without resizing. Hidden work is outside return time.",
                    "For the third park, close the entire guest process and both pages; start a new one from controller draft strings on return. Verify both renderer identities changed, versus neither on warm recovery. This is explicit eviction, not a memory-pressure event or a durable save.",
                    "Immediate presents the queued or first cold draw, then corrects any mismatch. Fenced waits on the parked view rather than exposing an unverified pair. Both acquire new paints only on failed checks, at most six candidates total. Neither advances the input test on a failed check. Both pay the classification cost.",
                    "XTest sends 1 then x, 2 then y through the focused release presenter. The controller routes the returned commands into the selected page. Check both guest replies and both visible drafts after each edit. The edit clock includes a 20 ms key hold; cumulative clocks include pane selection and fixture lookup, excluding the deliberate old-process challenge.",
                ]
            ),
            f"<p>{len(first_inputs)} verified edits across both arms. First verified frame is an operational readiness check, not a direct observation of when a key could first be accepted. The subsequent x and y establish that both paths worked. No key is sent during the redraw wait.</p>",
            "<h3>Did the first draw contain the right pixels?</h3><p>Counts of candidate pairs, before any hold or retry. Flat = a solid interior. Draft = unequal text-area pixels. Body = another non-strip difference. A pair may hit two categories. Tag only = content matches but at least one witness is missing or wrong. Both arms fence the setup seed. Last column counts wrong content actually exposed on first display.</p>",
            table(
                [
                    "Policy",
                    "Stage",
                    "Pairs",
                    "Flat",
                    "Draft",
                    "Body",
                    "Tag only",
                    "Shown wrong",
                ],
                firsts,
            ),
            f"<p>Compare every supplied pair with X-root RGB pixels except five border pixels per pane, up to 900 ms after the presenter header. {sum(max(s['error']) <= 3 for s in supplied)}/{len(supplied)} matched within three levels per channel, including the intentionally old deliveries. {sum(max(s['first_error']) > 3 for s in supplied)} needed a later read. Presentation accuracy is not content accuracy. These are sampled observations, not continuous scanout.</p>",
            "<h3>What the fence knows</h3>",
            "<p>The original sandboxed matrix Electron guests, SDK writers and bundled Gents transcript/composer run unchanged. A fixture observer samples the selected tab, actual textarea bytes and viewport at animation frames. It paints a small binary strip including a launch epoch into the bottom margin. Compare the strip in each returned bitmap against the controller’s expected values. This sees the content associated with a paint, not merely a successful save or repeated checksum.</p>",
            f"<p>Also require exact RGB outside the strip against independently opened, unmarked pages born at each requested size and draft. No previous draft or layout in that calibration process. Check composer contrast to exclude empty captures: {sum(e['attempts'] > 1 for e in calibrations)} of {len(calibrations)} reference pairs needed another draw. All four sets agreed on all nine pair checksums. CRCs document the comparison across runs; the fence compares pixels, not CRCs.</p>",
            figure(
                "references",
                "Independent composer crops: seed, resize return / x / y, same-size return / x / y, then cold x / y. Cold return reuses the preceding content with a new epoch.",
                428,
            ),
            "<h3>Would an older delivery overwrite a newer one?</h3><p>Inject real buffered images, separately from the primary timings. After each y, offer the earlier same-size return frame. After cold reconstruction, offer the previous process’s last image: text and layout match, epoch does not. Immediate sends the delayed image and restores the verified pair. Fenced declines it. These are controlled reorderings, not counts of spontaneous races.</p>",
            table(
                ["Policy", "Injected", "Pairs", "Wrong body", "Bad tag", "Sent"],
                controls,
            ),
            f"<p>Targeted repeats on egui, Qt and Tk: with the observer removed, {sum(wrong(visible(r['resize.return'])) for r in plain)}/3 immediate resize returns were wrong and {sum('blank' in visible(r['cold.return'])['pixels'] for r in plain)}/3 cold returns exposed a flat pane. Using only the strip for admission, {sum(wrong(visible(e)) for e in markers)}/{len(markers)} first visible return/edit pairs had incorrect content. These small reruns isolate possibilities, not rates.</p>",
            f"<p>Offline negative controls substitute a flat pane, the other session or a stale body with a current strip. Flat and swapped examples failed both tests. The marker alone passed {sum(t == ['draft', 'pass'] for t in torn)}/{len(torn)} deliberately mixed examples even though the composer was wrong. This is why the strict fence checks content too. A strip does not bind unrelated paint layers atomically.</p>",
            "<h3>Each desktop · one journey per policy</h3><p>Immediate / fenced. Counts out of nine first displays, then ms to the first verified pair from return. Last column: fenced median from individual x or y press through verified pixels, six edits per host.</p>",
            table(
                ["Desktop", "Wrong", "Resize ms", "Same ms", "Cold ms", "Edit ms"],
                clients,
            ),
            bullets(
                [
                    "Two simultaneous private software Xvfb seats in reverse client order, then the controls. Shared machine load, offscreen capture, SDK, fixture, Python transport and observer timing all contribute. One run per cell cannot rank toolkits or establish tail latency.",
                    "The exact reference fence is viable for this deterministic fixture, not arbitrary live chat. Fonts, caret, scroll position or animation could reject valid work. The strip is reversible synthetic ASCII, not a privacy or integrity mechanism. Never encode user drafts this way. Same-content changes within one epoch are indistinguishable.",
                    "For a real host, bind a non-content revision, attachment generation and layout to an atomic compositor submission, keep the old preview noninteractive and fail closed on timeout. That protocol, race-free cancellation, real keyboard focus during recovery and animated or untrusted guests remain untested.",
                ]
            ),
            f"<p>Excluded development pilots: {early} egui attempts stopped at the content deadline. The first three used image-object equality that could reject identical RGB. Pixel comparison then exposed two invalid white calibration images that passed a brightness test. The recorded runs require contrast instead. The pilot records are retained.</p>"
            if early
            else "",
            details("Replay recovery and diagnostic controls", REPLAY),
        )
    )
