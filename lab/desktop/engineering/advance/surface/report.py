"""Single-widget VT viewport: observations from the private X11 run."""

from html import escape
import json
from pathlib import Path

from ...report import cards, panels


REPLAY = r'''# Bash, from the checkout root on x86-64 Linux. Use a writable, executable TMPDIR.
set -euo pipefail
s=$(mktemp -d "${TMPDIR:-/tmp}/surface-kit.XXXXXXXX")
mkdir "$s/root"
while read -r name version sha; do
    url=https://archive.archlinux.org/packages/${name:0:1}/$name
    curl -fsSL "$url/$name-$version-x86_64.pkg.tar.zst" -o "$s/pkg"
    echo "$sha  $s/pkg" | sha256sum -c -
    bsdtar -xf "$s/pkg" -C "$s/root" usr
done <<'END'
libghostty-vt 1.0.2-1 01e22903cee27febfae677e427625e6d7f78116c1fa4e0d54750a3bd56118b62
simdutf 9.3.3-1 467877939c1cb41d40b7c8b6621d7c79d5743a09ac766f0244c45f6c8fdc58b6
xorg-server-xvfb 21.1.26-1 67fb3d52b7658bf610449cb83b97a224ea683d7486b612995b4d10ec26a1a9af
xorg-xauth 1.1.5-1 df9e0d1f29ae0135a49b17157841a4cc7c97869f9f27fd7480fff64f9afb94b7
END
GHOSTTY_PREFIX="$s/root/usr" bash lab/desktop/engineering/advance/surface/run.sh "$s/out"
cat "$s/out/results.json"
printf 'Captures and results: %s/out\n' "$s"'''


def chapter(table, figure, bullets):
    r = json.loads(Path(__file__).with_name("results.json").read_text())
    area = r["width"] * r["height"]
    start, end = r["start"], r["end"]
    split = sum((r["raw_mark_only"], r["raw_low_surrogate_only"]))
    shots = [
        ("Drag", "selected", "Reverse drag: from the right half of 界 to the accented e. The blue cell after 𝕏 represents the line break."),
        ("Recolor", "updated", "Same text, same selection. The six cells behind PASS turn from amber to green."),
        ("Alternate", "alternate", "The alternate screen replaces the text. The toolkit now selects cluster, not the primary range."),
    ]
    geometry = []
    for key, name, result in [
        ("combining", "e + U+0301", "Starting at the mark also selects the e."),
        ("supplementary", "𝕏 · U+1D54F", "Selecting either surrogate copies the whole character."),
        ("wide", "界 · U+754C", "Both columns hit the same offset. No spacer is copied."),
    ]:
        c = r["clusters"][key]
        geometry.append([name, str(c["offset"]), str(c["units"]), f'{c["pixels"]} px', result])
    return (
        '<p><strong>Use one coordinate map.</strong> A single Qt widget paints the styled Ghostty grid and exposes its text to QAccessible. A reverse mouse drag and a toolkit selection starting inside the accent produced identical pixels and clipboard text. There is no text widget behind the painting.</p>'
        + cards([
            ("Selection", f"[{start}, {end})", f"{end-start} UTF-16 units across two rows. {r['selection_pixels']:,} pixels changed.", False),
            ("Repaint", f"{100*r['paint_area']/area:.2f}%", f"Qt repainted {r['paint_area']:,} of {area:,} pixels for a color change.", False),
            ("Raw reads", f"{split} of 2 split", "Selection snaps to whole clusters. Arbitrary text slices do not.", bool(split)),
        ])
        + panels("advance-surface", [
            (label, figure(f"engineering/advance/surface/{name}.png", caption))
            for label, name, caption in shots
        ])
        + '<h3>What the clipboard returned</h3><pre><code>' + escape(r["copied"]) + '</code></pre>'
        + table(["Cluster", "Offset", "UTF-16 units", "Width", "Observed boundary"], geometry)
        + bullets([
            f"The badge background changed from {r['before']} to {r['after']} in both the accessible attributes and the screen capture. {r['changed_pixels']:,} pixels differed, all inside the 72 × 28 px strip. Repeating that write repainted {r['identical_write_area']} pixels.",
            f"Switching screens cleared selection in both directions. The text interface went from {r['primary_units']} to {r['alternate_units']} UTF-16 units, copied “{r['alternate_copied']}”, then returned to the original text. Reselecting the original range reproduced the green frame pixel for pixel.",
            "Keep selection cluster-aware. Reading just the second unit through text() returned an isolated accent or an unpaired low surrogate. A reader that indexes by one UTF-16 unit at a time can still split the text.",
        ])
        + '<details><summary>Reproduce the private display trial · method, dependencies and limits</summary>'
        + f'<p>One synthetic 58 × 10 viewport, 12 × 28 px cells, 20 px margins. Qt {r["qt"]} ({r["platform"]}, scale 1), libghostty-vt {r["ghostty_headers"]}. The runner links the existing terminal/grid.c helpers. It uses an empty home and an authenticated 1024 × 600 Xvfb, with no host display or session bus. No keeper, PTY, or user data is involved.</p>'
        + '<p>On an Arch-compatible host, install Bash, curl, coreutils, libarchive (bsdtar) and the runtime libraries for Xvfb and Qt’s xcb plugin. Host pins: gcc 16.2.1+r501+g4c5507b1d4e9-1, pkgconf 3.0.11-1.1, qt6-base 6.12.1-1.1 (Widgets and Test), highway 1.4.0-1.1, xorg-xkbcomp 1.5.0-1.1, util-linux 2.42.4-1.1, noto-fonts 1:2026.12.01-1, noto-fonts-cjk 20240730-1, fontconfig 2:2.18.4-1.1, freetype2 2.15.0-1.1. The following downloads are extracted locally, not installed.</p>'
        + '<pre><code>' + escape(REPLAY) + '</code></pre>'
        + '<p>Each VT write rebuilds the active grid from graphemes, width flags and RGB styles. A span owns one screen rectangle and a half-open interval in a single UTF-16 string. Hard breaks take the first trailing blank; unused padding is omitted. Style changes compare spans and invalidate only changed rectangles. Text or screen replacement clears the range and requests a full paint. Small paint damage does not mean cheap parsing: all 580 grid positions are read per write.</p>'
        + '<p>Qt Test delivers the drag and Ctrl+C directly to the widget. The probe queries the registered QAccessibleTextInterface, checks global rectangles and point offsets, then compares the toolkit range with the same-process Qt clipboard. Paint area is the union of QPaintEvent regions; pixel differences use synchronized root-window crops, not a widget render. The run stops on mismatched text, geometry, colors, unexpected damage or failed restoration. Font changes may affect exact pixel counts.</p>'
        + '<p>This tests the toolkit API, not AT-SPI delivery, spoken output, external clipboard clients or physical input. The fixture covers RGB, bold and single underline, up to 64 code points per cluster and no soft wraps. No resizing, history, bidi, shaping across cells, indexed colors or throughput claim. The fixed viewport has nothing to scroll. Use the span model for the next trial; do not scale the full-grid scan to a production renderer.</p></details>'
    )
