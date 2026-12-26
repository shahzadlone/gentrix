"""Compare visible identity independently of transport integrity."""

from matrix.report import NAMES

LANES = ("gpu", "xvfb")


def clean(row):
    return (
        row["phase"] == "complete"
        and row["exit"] == 0
        and row["final"] == 0
        and len(row["splits"]) == 6
        and all(held and not delta for _, _, held, delta in row["splits"])
        and len(row["binary"]) == 4
        and all(held for _, held in row["binary"])
        and row["sentinels"] == [[13, 10, 26], [13, 10, 26]]
    )


def metric(data, name):
    runs = [data[l][name] for l in LANES]
    ok = sum(clean(r) for r in runs)
    glyphs = min(sum(bool(k) for k in r["differences"][2:]) for r in runs)
    return (
        f"{glyphs}/2",
        f"Distinct symbol pairs · {ok}/2 complete stream trials",
        glyphs < 2 or ok < 2,
    )


def section(data, table, bullets, details, desk):
    rows = []
    samples = [v for lane in LANES for v in data[lane].values()]
    for n, label in NAMES.items():
        group = [data[l][n] for l in LANES]
        a, b = group

        def count(key, i, first=a, second=b):
            x, y = first[key][i], second[key][i]
            return str(x) if x == y else f"{x} / {y}"

        rows.append(
            [
                label,
                *[count("differences", i) for i in range(4)],
                count("identity", 0),
                count("identity", 1),
                sum(clean(g) for g in group),
            ]
        )
    return (
        desk
        + f"<p><strong>{sum(not s['identity'][0] for s in samples)}/30 long title pairs had identical title crops when the only difference was at the end.</strong> With the same short identifiers near the start, {sum(bool(s['identity'][1]) for s in samples)}/30 differed. Vizia wrapped the suffix onto a second line. This is an argument for keeping a visible disambiguator, not permanently showing every internal ID.</p>"
        + table(
            [
                "Adapter",
                "Accent",
                "NFC/NFD",
                "East/west",
                "Colors",
                "ID last",
                "ID first",
                "Stream /2",
            ],
            rows,
        )
        + "<p>Counts are pixels differing in at least one RGB channel in the 488 × 51 title region. One number when the two seats agree, GL / Xvfb otherwise. Nonzero is not proof of legibility. A zero for canonically equivalent spellings is usually desirable. Pixel equality does not establish session identity.</p>"
        + bullets(
            [
                "Compare resume and résumé, two Unicode encodings of résumé, the characters for east and west, and two colored circles. egui, Swing and Dear ImGui had identical crops for east and west. Rune joined them for the color pair. This describes the tested adapter, fonts and fallback configuration, not language support throughout the toolkit.",
                "The long title differs only in #17 versus #24. Repeat with that token just after Review, ahead of the name. Repeat the two ambiguous symbol pairs with the same prefixes. None of the 90 prefixed comparisons collided. The token is a fixture, not a recommended global naming scheme.",
                "Prefer machine or project context before an elided title when duplicates exist. Provide a searchable short handle and expose full context to assistive technology. Bind the action to an opaque ID, never a normalized label or color. A unique prefix cannot fix missing glyphs.",
            ]
        )
        + "<h3>Can we blame a broken byte stream?</h3>"
        + f"<p>{sum(clean(r) for r in samples)}/30 complete transfers passed. All six non-ASCII titles were sent again with a 40 ms pause after the lead byte of the first non-ASCII code point. Require the previous crop and marker at the pause and compare the finished crop to that same client’s uninterrupted title. All 180 pairs matched, including the identical-looking labels.</p>"
        + "<p>Then change the split from 560 to 448. Pause after the first image byte, at the pane boundary, three bytes into the right image and just before the final byte. Require unchanged pane crops at each pause. Finish both images, test 15 locations, and read RGB 13, 10, 26 inside each pane to catch text-mode conversion of CR, LF or Ctrl-Z. Restore the accented title and require clean EOF. These are 120 observations, not continuous monitoring.</p>"
        + "<p>Fresh processes ran in disposable working directories containing spaces, accents and Japanese characters. Opposite client order on the two Linux displays. A preliminary title run omitted long IDs. An intervening harness attempt checked the old header bit and timed out before the first identity comparison. The published run alternates the expected bit for every packet and reruns all comparisons. A 40 ms settling interval after a marker is a sampling choice, not proof of readiness.</p>"
        + "<h3>Native target checklist</h3><p>Only Linux x86-64 was available. The portable runner reuses the existing Windows foreground-client and macOS window-only captures. Neither native build nor OS results are inferred from these Linux runs. Use a dedicated unlocked console, verify text fallback, DPI, profile paths and binary pipes again on each platform. Keep window permissions and full screenshots private.</p>"
        + details(
            "Replay on Windows x64 or Apple silicon · not run here",
            """# From the Gentrix root, use native Python 3.11+, Pillow, JDK 21, the target SDKs,
# existing effects/platforms/stage.py prerequisites, and a fresh scratch folder.
# Windows: 100% scale. macOS: Quartz and preauthorized Screen Recording.
# 1344 x 900 logical workspace; no other apps visible. Use native paths.
python lab/desktop/effects/platforms/stage.py release
python lab/desktop/adaptation/stream/probe.py samples release --isolated-desktop --fonts regular.ttf bold.ttf mono.ttf
# Check samples/results.json and review title crops before sharing. This does not
# exercise a native PTY, installer, signing path or screen-reader implementation.""",
        )
    )
