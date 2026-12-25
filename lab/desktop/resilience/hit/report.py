"""Distinguish pointer coordinates from the geometry a person could see."""

from collections import Counter
from statistics import median

from matrix.report import NAMES

SEATS = ("gpu", "xvfb")
ARMS = {
    "now": "Immediate",
    "8ms": "8 ms",
    "16ms": "16 ms",
    "confirmed": "Confirmed",
    "outside": "Outside sweep",
}
REPLAY = '''# M = unpacked matrix release tree, R = private scratch directory.
# For the historical before arm use release packages built at 9bba354.
# Current sources already include the four missing input callbacks.
live=lab/desktop/composition/live/run.sh
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
paired() {
  LIVE_PATH=xvfb bash "$live" "$1" "$R/$2x" --hit "${reverse[@]}" & sw=$!
  LIVE_PATH=gpu bash "$live" "$1" "$R/$2" --hit
  wait "$sw"
}
paired "$M" hit
# JDK, IMGUI_ROOT, Cargo offline cache, GLFW and GL required.
bash lab/desktop/resilience/hit/build.sh "$R/variants" iced rune swing imgui
for app in egui slint gpui dioxus freya floem vizia electron qt gtk tk; do
  ln -s "$M/release/$app" "$R/variants/release/$app"
done
paired "$R/variants" fresh
# After peer delivery and both Floem controls, freeze the shared samples:
python3 -B lab/desktop/resilience/collect.py "$R" "$R/export" "$WIDE_SAMPLES"'''


def classify(sample):
    _, _, issued, x, y, pre, post, observed, *_ = sample
    if observed != [x, y]:
        return "unconfirmed"
    if pre is None or pre != post:
        return "ambiguous"
    return "match" if (x < 224 + pre) == (x < 224 + issued) else "other"


def samples(data, name):
    return [s for seat in SEATS for s in data[seat][name]["samples"]]


def metric(data, name):
    confirmed = [s for s in samples(data, name) if s[0] == "confirmed"]
    n = sum(classify(s) == "match" and s[5] == s[2] for s in confirmed)
    return f"{n}/12", "Resized pane · confirmed geometry", n != 12


def options(label, key, items):
    buttons = "".join(
        f'<button data-{key}="{value}" aria-pressed="{str(i == 0).lower()}">{title}</button>'
        for i, (value, title) in enumerate(items.items())
    )
    return (
        f'<div class="choice {key}" role="group" aria-label="{label}">{buttons}</div>'
    )


def replay():
    return (
        '<div id="split-lab">'
        + options("Client", "desk", {"qt": NAMES["qt"], **NAMES})
        + options("Display", "seat", {"gpu": "GL · Xwayland", "xvfb": "Xvfb"})
        + options("Press timing", "arm", ARMS)
        + """<div class="record"><div class="line"><div class="stamp"></div><div><button class="prev" aria-label="Previous resize">←</button><button class="next" aria-label="Next resize">→</button></div></div>
    <div class="plane" role="img"><div class="seen"></div><strong>Ridgeline</strong><strong>Review</strong><i class="wanted"></i><i class="touch"></i></div>
    <div class="keyline"><span>Visible split</span><span>Requested</span><span>Press</span></div>
    <div role="status"><h3></h3><p></p></div></div></div>"""
    )


def section(data, table, bullets, details):
    rows = []
    for key, title in ARMS.items():
        group = [s for n in NAMES for s in samples(data, n) if s[0] == key]
        counts = Counter(map(classify, group))
        rows.append(
            [
                title,
                len(group),
                *[counts[k] for k in ("match", "other", "ambiguous", "unconfirmed")],
                f"{median(s[8] for s in group):.2f}",
            ]
        )
    comparison = []
    for name, label in NAMES.items():
        before = samples(data["original"], name)
        after = samples(data, name)
        comparison.append(
            [
                label,
                *[sum(s[7] == s[3:5] for s in group) for group in (before, after)],
                *[
                    sum(classify(s) == "other" for s in after if s[0] == arm)
                    for arm in ARMS
                ],
            ]
        )
    return (
        replay()
        + """<p>The replay reconstructs one measured press at a time. The dashed line is the split the broker requested. The solid line comes from matching screen pixels. When the lines disagree, a single x coordinate can point at two different agents. No command was dispatched.</p>"""
        + table(
            [
                "When to press",
                "Trials",
                "Same pane",
                "Other pane",
                "Unclear pixels",
                "Bad echo",
                "Actual wait¹ ms",
            ],
            rows,
        )
        + """<p>¹ Median after flushing the resize to the app, including the first screen read. “Confirmed” waited for the new divider. Outside presses were immediate but beyond both divider positions. Other arms tapped the swept area. A correct coordinate is not necessarily a correct destination.</p>"""
        + bullets(
            [
                "Calibrate four native text layouts at widths 448, 512, 608 and 672. Move through them and back. Wait for each preceding split before sending another; rotate the five conditions by host. Sample a 270 × 28 strip crossing the divider just before and after the XTEST press. Release after 16 ms. Require the app to echo the exact x and y within 350 ms.",
                "Count a pane disagreement only with a matching coordinate and identical calibrated crops around the press. Keep an unrecognized or changing crop separate. These X root reads bracket a synthetic request, not physical scanout, a release gesture, or proof a person chose the other pane.",
                "Bind input to a presented view and layout revision. If a press crosses an uncertain boundary, do not execute a destructive action after reflow. Outside that area, the pane identity can stay stable even though local button coordinates move. Check the actual control before invoking it.",
            ]
        )
        + "<h3>Missing mouse callbacks are not toolkit failures</h3>"
        + table(
            ["Host", "Exact before /60", "Exact after /60", *ARMS.values()], comparison
        )
        + """<p>The last five columns count other-pane interpretations out of 12 each, not missing callbacks. The original Iced, Rune, Swing and Dear ImGui lab adapters had no pointer echo. Add primary-button reporting to their native event paths and rerun all 15. The other eleven binaries were unchanged. The final v key verifies focus remains usable. Neither build is a shipping Gentrix app.</p>"""
        + details("Repeat the two builds and both display paths", REPLAY)
    )
