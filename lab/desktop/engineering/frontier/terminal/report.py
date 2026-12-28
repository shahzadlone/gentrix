"""Input under pressure, history retention and the cursor after a resize."""
from html import escape
from math import ceil
from statistics import median

from ...report import panels, read


REPLAY = '''# Bash at the checkout root. Use a short, executable local filesystem.
set -euo pipefail
umask 077
s=$(mktemp -d /tmp/gt.XXXXXXXX)
export TMPDIR="$s" GHOSTTY_PREFIX="${GHOSTTY_PREFIX:-/usr}"
export DEFRA_KIT="$s/kit"
bash lab/storage/fetch.sh "$DEFRA_KIT"
bash lab/workbench/build.sh "$s/bin"
# For a staged prefix, add its Python modules and X tools if needed.
export PATH="$GHOSTTY_PREFIX/bin:$PATH"
export PYTHONPATH="$GHOSTTY_PREFIX/lib/python3.14/site-packages${PYTHONPATH:+:$PYTHONPATH}"
bash lab/desktop/engineering/frontier/terminal/run.sh "$s/bin" "$s/proof"
cat "$s/proof/results.json"
printf 'Five private-display captures: %s/proof/images\\n' "$s"'''


def margin(cursor):
    """Visualize recorded insertion positions; the bars are not screenshots."""
    frames = []
    for c in cursor:
        w = c["width"]
        if c["columns"] != w or c["text"] != "ascii":
            continue
        lanes = []
        for mode, label in [("immediate", "Shrink in app"), ("deferred", "Shrink after return")]:
            x, y = c[mode]["cursor"]
            verdict = "Appended" if c[mode]["appended"] else "Overwrote"
            lanes.append(
                f'<div><b>{label}</b><div class="position" style="--width:{w}">'
                f'<span style="grid-area:{y+1}/{x+1}"></span></div>'
                f'<small>{verdict} · row {y+1}, col {x+1}</small></div>'
            )
        frames.append((f"{w} cols", '<div class="lanes">' + ''.join(lanes) + '</div>'))
    return ('<p>Pick a width. The first row is exactly full. The marker is the measured cursor '
            'before writing, not a screenshot. Positions here count from one.</p>'
            + panels("cursor-case", frames))


def chapter(table, figure, bullets, cursor):
    r = read("frontier/terminal")
    live, direct = r["live"], r["direct"]
    fresh, later = r["fresh"], r["reflow"]
    wrapped, full = direct["wrapped"], direct["overflow"]
    names = {"quiet": "Quiet", "paced": "Paced", "free": "Unpaced"}

    def shot(key, caption):
        return figure("engineering/frontier/terminal/images/" + key + ".webp", caption)

    def dims(size):
        return " × ".join(map(str, size))

    def pos(point):
        return f"({point[0]}, {point[1]})"

    load_rows, cpu_rows, advances = [], [], 0
    for mode, name in names.items():
        runs = [x for x in r["load"] if x["mode"] == mode]
        samples = [pair for x in runs for pair in x["samples_ms"]]
        accepted, visible = zip(*samples)
        duration = sum(x["duration_ms"] for x in runs)
        elapsed = sum(x["sample_ms"] for x in runs)
        volume = sum(x["bytes"] for x in runs)
        advances += sum(x["advanced"] for x in runs)
        load_rows.append([name, f'{sum(x["rows"] for x in runs):,}', f'{1000*volume/duration/2**20:.2f}',
                          f'{median(accepted):.2f}', f'{median(visible):.2f}',
                          f'{sorted(visible)[ceil(.95*len(visible))-1]:.2f}', f'{max(visible):.2f}'])
        cpu = [sum(x["processes"][key]["cpu_ms"] for x in runs) / elapsed
               for key in ("keeper", "workbench", "window", "bash")]
        cpu_rows.append([name, f'{elapsed:.0f} ms', *(f'{100*v:.1f}%' for v in cpu),
                         f'{100*sum(x["producer_cpu_ms"] for x in runs)/duration:.1f}%'])
    painted = [[names[x["mode"]], f'{x["rows"]:,}', f'{median(x["paint_ms"]):.1f}',
                f'{min(x["paint_ms"]):.1f}–{max(x["paint_ms"]):.1f}'] for x in r["keyboard"]]
    n = sum(len(run["samples_ms"]) for run in r["load"])
    initial = full["baseline"]["complete_lines"]
    remaining = full["primary"][-1]["complete_lines"]
    body = (
        '<p><strong>Keep the live shell. Do not promise lossless resizing.</strong> '
        f'Bash received all {n} timed lines once and in order, including during continuous output. '
        f'But narrowing an already full terminal discarded {initial-remaining:,} more complete records. '
        'And after resizing an alternate screen, the primary text looked right until the next write landed inside a word.</p>'
        '<h3>When does a line reach the screen?</h3>'
        '<p>One interactive Bash, one keeper, one workbench and an open Qt window. '
        'A background job wrote batches of 32 Unicode rows to the same PTY, either every 2 ms or as fast as writes returned. '
        'Bash read the foreground input with echo off and wrote a distinct receipt above the scrolling region. '
        'The quiet control ran the same loop without traffic.</p>'
        + table(["Output", "Rows", "MiB/s", "Send p50", "Seen p50", "Seen p95", "Seen max"], load_rows)
        + f'<p>Milliseconds from requesting a line to the send reply, then to the first workbench snapshot containing its Bash receipt. Both clocks start together. '
        f'Batch numbers advanced between {advances} of 90 consecutive loaded observations. These are socket measurements, not frame times.</p>'
        + table(["Qt input", "Rows during run", "Enter → pixel median (ms)", "Range (ms)"], painted)
        + '<p>In a separate pass the desktop took the writer. XTEST typed six alternating words per condition. '
        'We timed Return until a newly colored square appeared in the actual window, then checked its text and the Bash input log. '
        'The desktop polls every 150 ms: a quick write reply is not a promise of immediate visual feedback. '
        'Use change notifications with a bounded paint cadence; keep admission of input independent of rendering.</p>'
        + '<details><summary>Output in motion and CPU cost</summary>'
        + shot("traffic", "Paced warm-up. Bash acknowledged probe-15 on row one. The desktop was a reader; another workbench client held the writer.")
        + table(["Output", "Measured", "Keeper", "Workbench", "Qt", "Bash", "Producer"], cpu_rows)
        + f'<p>Percentage of one logical CPU. The first four columns of process costs use Linux user + system ticks '
        f'({r["ticks_per_second"]} Hz) between READY and the final receipt, including think time. The producer uses its own process clock and lifetime inside the loop, including startup of the READY marker and shutdown. '
        'Small or zero deltas are coarse samples, not proof of free execution. No X server, driver, admission node or test-client CPU is attributed.</p></details>'
    )

    history_rows = []
    for i, size in enumerate(direct["sizes"]):
        a, b = wrapped["primary"][i], full["primary"][i]
        step = live["changes"][i]
        history_rows.append([dims(size), f'{a["history"]:,}', f'{b["history"]:,}', f'{b["complete_lines"]:,}',
                             f'{step["history"]:,}', f'{step["ms"][1]:.2f}'])
    rss = live["rss_kib"]
    body += (
        '<h3>Scrollback is not an archive</h3>'
        '<p>Two fresh Ghostty terminals started at 120 × 40 with the keeper’s 10,000-line history setting. '
        'The first held 1,200 long, wrapped records. The second received 14,000 shorter numbered records. '
        'We read the entire retained screen, joining soft wraps, and compared the UTF-8 bytes against the source after every step. '
        f'All 1,200 long records survived. In the second case the initial suffix contained {initial:,} complete records including the active rows. '
        f'It fell to {remaining:,} after the first narrowing and did not grow back. The remaining bytes matched an exact suffix, not a sample of line numbers.</p>'
        + table(["PTY size", "Long · history rows", "Full · history rows", "Full · records left", "Keeper history rows", "Live ms"], history_rows)
        + f'<p>First cycle. History counts exclude active rows. Bash also sent the same full stream to the real keeper. '
        f'Its first snapshot reported {live["history"]:,} rows behind the screen; only the final {live["visible"]} physical rows came through to the desktop. '
        f'The control journal returned a gap and the last {live["tail_bytes"]:,} raw bytes, not the history. '
        'The real history counts matched the direct experiment at all four sizes. Live time includes the resize response and fetching the new workbench pane.</p>'
        + f'<p>Keeper RSS before the file, after ingestion and after returning wide: {rss[0]/1024:.1f} → {rss[1]/1024:.1f} → {rss[-1]/1024:.1f} MiB. '
        'These are process snapshots, not allocation peaks. Reserve a separate, bounded history reader with explicit truncation and stable row anchors. '
        'Do not treat an active-grid scrollbar or a raw byte journal as recoverable scrollback.</p>'
    )
    body += (
        '<h3>What happens to the visible cells?</h3>'
        '<p>Shrinking the actual Qt window from 1,380 to 920 px left the pane and PTY at 120 × 40. '
        'An independent size grant, not the widget, drove three cycles through the four sizes above, first on a fresh shell and again after the traffic and history tests. '
        'Every return to 120 × 40 reproduced the entire primary pane, including styles, cursor, cluster positions and hard breaks.</p>'
        + f'<p>At 37 columns the fresh grid had {fresh["primary"][0]["wraps"]} soft breaks. '
        f'Later, even after clearing the display and scrollback, {later["primary"][0]["history"]} rows moved into history on narrowing and the title vanished. '
        'Widening recovered it. This is a difference between two points in a session; the experiment does not isolate a single triggering operation.</p>'
        + '<details><summary>See the same eight logical lines in three active grids</summary>'
        + shot("wide", "Fresh · 120 columns. The cursor follows END. The title and final line have distinct foreground styles.")
        + shot("narrow", "Fresh · 37 columns. The wide character on Ridge moves to the next row, leaving a spacer at the margin.")
        + shot("later", "Later · 37 columns. The active grid starts at Ridge. A resize can move rows out of reach even when the visible grid has blank rows.")
        + '</details><h3>Leaving the alternate screen</h3>'
        + '<p>Without resizing, entering and leaving DEC mode 1049 restored the exact primary pane both times. '
        'With the four resizes, the alternate line lost its right-hand EDGE marker and never recovered it. '
        f'The primary text returned, but its zero-based cursor changed from {pos(fresh["before"])} to {pos(fresh["after"])} in both passes through the fixture. '
        'Bash then printed one exclamation mark without moving the cursor.</p>'
        + '<pre><code>' + escape(fresh["original"] + "\n" + fresh["marked"]) + '</code></pre>'
        + shot("marker", "The exclamation mark replaced the e in survey instead of following END. This is a terminal write, not a simulated cursor overlay.")
        + f'<p>Direct Ghostty reproduced the distinction without Qt or a PTY. The long-record cursor moved from {pos(wrapped["primary"][-1]["cursor"])} to {pos(wrapped["restored"]["cursor"])}; '
        f'the full-stream cursor moved from {pos(full["primary"][-1]["cursor"])} to {pos(full["restored"]["cursor"])}. '
        'Both retained the primary text and both overwrote content on the next write. Require a correct next write, not just matching screenshots, before enabling automatic PTY resizing. '
        'An alternate-screen program that redraws on a size signal may behave differently.</p>'
    )
    def passes(cases, policy):
        return f'{sum(c[policy]["appended"] and c[policy]["wide_ok"] for c in cases)} / {len(cases)}'

    within = [c for c in cursor if c["columns"] < c["width"]]
    beyond = [c for c in cursor if c["columns"] >= c["width"]]
    body += (
        '<h3>Does changing the order prevent the overwrite?</h3>'
        '<p>Yes, for this fixture. We created a new VT for each policy. After the primary line, '
        'either shrink it normally, shrink while the alternate screen is active and return, or '
        'return first and shrink before the next write. Count a pass only if the exclamation mark '
        'appended to the exact unwrapped line and still matched after widening.</p>'
        + margin(cursor)
        + table(['When to shrink', 'Cursor still fits', 'At or beyond new width'], [
            (label, passes(within, key), passes(beyond, key))
            for key, label in [('primary', 'Primary only'), ('immediate','While alternate is active'),
                               ('deferred','Immediately after returning')]
        ])
        + '<p>Widths 23, 37, 57 and 80; line lengths width − 2, − 1, exact width, + 1, + 9, and 119 cells. '
        'ASCII and a combining, wide and supplementary prefix used the same column counts. '
        'Even the failing cases had matching text before the write. At exact width the insertion point is '
        'already off the right edge.</p>'
        '<p><strong>Do not freeze all alternate-screen apps.</strong> The deferred control avoids the overwrite '
        'but also denies the full-screen program its new geometry. Keep observer resizes local. The next '
        'writer-side fix must preserve a logical saved cursor while still delivering the resize to the running '
        'application. No prompt rewriting or synthetic cursor keys.</p>'
    )
    costs = []
    for label, arm in [("Long", wrapped), ("Full", full)]:
        runs = arm["samples"]
        costs.append([label, f'{arm["stream_bytes"]:,}', f'{median(x["feed_ms"] for x in runs):.2f}',
                      *(f'{median(t for x in runs for t in x["resize_us"][a:b])/1000:.2f}'
                        for a, b in [(0, 1), (1, 8), (8, 12)])])
    return (
        body + '<details><summary>Replay, timing boundaries and limits</summary>'
        + f'<p>Linux x86-64, Python {r["python"]} with Pillow and python-xlib, libghostty-vt {direct["headers"]} headers and matching library, Qt 6.12.1 with xcb, '
        'Bash, C and C++ compilers, pkg-config, locked Rust builds, DefraDB.rs 0.20.0, Xvfb, XTEST, xauth, xdpyinfo, mcookie, Noto Sans Mono, math and CJK fallbacks. '
        'Use the native workbench prerequisites. No WebEngine feature is exercised. With matching staged binaries, skip the two build/setup commands and supply their directory and DEFRA_KIT. '
        'The runner uses a disposable home, authenticated Xvfb without TCP, same-user Unix sockets, a new keeper and no external services during the trial.</p>'
        + '<pre><code>' + escape(REPLAY) + '</code></pre>'
        + table(["Direct VT", "Bytes fed", "Feed ms", "First shrink ms", "Next 7 ms", "Alternate ms"], costs)
        + bullets([
            'Direct costs are medians per call over three fresh terminals per stream. Feed is one CRLF write. Two primary cycles and one alternate cycle use the same size sequence. Python times the native calls with a monotonic clock; full-screen formatting and comparisons are outside the resize times. The first shrink of the full stream also discards records.',
            'The helper links the keeper’s grid.c with no byte cap and a 10,000-line setting. The formatter trims trailing whitespace; the numbered records have none. It compares complete text, not styles or shell state. Direct snapshots are not a way to read private history out of the running keeper.',
            'The live fixture independently predicts physical rows, right trimming, wrap ends, spacer heads and UTF-16 cluster entries for e + U+0301, 界 and 𝕏. It accounts for hidden rows using the keeper’s count and checks terminal dimensions on the slave PTY. This is not a general Unicode width oracle, bidi test or guarantee for arbitrary fonts.',
            'One paced warm-up with capture is excluded. Three rotated runs per mode, 16 lines per run, 18 ms delay before each, one outstanding line, no retries. Snapshot polling waits 0.5 ms between misses. Rates use producer payload before PTY newline expansion and its own elapsed time. The scrolling region is rows 2–26, so this stresses repaint traffic separately from the full-history file.',
            'Enter-to-pixel is a separate six-sample check per mode with varied delays before typing. The client checks a 100 × 48 pixel crop about every 2 ms for the next swatch, then verifies the line. Timings include XTEST and sampling, not physical input, compositor scanout or a human reaction. The result is not a latency bound, sustained thermal test, GPU measurement or long-session memory profile.',
        ]) + '</details>'
    )
