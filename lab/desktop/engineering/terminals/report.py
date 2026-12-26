"""Desktop engineering chapter: shared terminal evidence, never per-client scores."""
from statistics import median


ENGINES = ('Ghostty', 'Alacritty', 'WezTerm')
NAMES = ('libghostty-vt 1.1.0', 'alacritty_terminal 0.26.0', 'wezterm-term d3ea91de7c')


def typography(data, table, details):
    glyphs = data['glyphs']
    samples = [(key, m) for cases in glyphs.values() for key, m in cases.items()]
    missing = sum(m['missing'] > 0 for _, m in samples)
    without = sum(m['noFallbackMissing'] > 0 for _, m in samples)
    rows = []
    for engine in ENGINES:
        for mode in ('default', '2027'):
            deltas, masks = [], []
            for key, m in samples:
                cols = data['width'][mode][key][engine][0]
                deltas.append(m['advance'] - m['cell'] * cols)
                masks.append(m['columns'][str(cols)])
            def hits(field):
                return sum(x[field] > 0 for x in masks)
            rows.append([engine + ' · ' + mode, f'{sum(d != 0 for d in deltas)}/{len(deltas)}',
                         f'{min(deltas):+} to {max(deltas):+}', f"{hits('clip')} / {hits('overlap')}",
                         f"{hits('fitClip')} / {hits('fitOverlap')}", f"{min(x['scale'] for x in masks):.0%}"])
    sizes = list(glyphs)
    runs = [f'{size}px · zero advances {cases["accent"]["cell"]}px' for size, cases in glyphs.items()]
    for key in glyphs[sizes[0]]:
        probes = [cases[key] for cases in glyphs.values()]
        families = ', '.join(dict.fromkeys(m['font'] for m in probes))
        runs.append(f"{key:8} {' / '.join(str(m['advance']) for m in probes):16} {families}")
    return (
        '<h3>Fallback finds glyphs, not cell boundaries</h3>'
        f'<p>Shaped and rasterized all eight original clusters at {", ".join(sizes)} px with Noto Sans Mono, '
        f'Pango and Cairo. Disabling fallback gave missing glyphs in {without}/{len(samples)} cases; enabling it '
        f'left {missing}. The ASCII zero sets the cell pitch. Compare Pango’s natural position of a following '
        'vertical bar with each terminal’s <em>whole-write</em> marker column times that pitch. Positive drift '
        'means the shaped line places the bar too far right.</p>'
        + table(['Width source', 'Nonzero drift', 'Range · px', 'Outside / touch', 'After fit', 'Smallest scale'], rows)
        + '<p>Outside counts masks with ink beyond the allotted columns. Touch means ink intersects the bar '
        'raster at the requested cell boundary, using an alpha threshold of 8/255 for both. The fit control '
        'keeps the baseline, uniformly reduces only overflowing ink and centers it with a one-pixel filter margin. '
        'No masks disappeared. Zero collisions can still mean tiny glyphs: agree on widths before shrinking '
        'fallback runs. With Ghostty 2027 the worst fit left 80% of original size versus 33% at default widths.</p>'
        + '<p>Offscreen ARGB32, not a renderer embedded in any of the 15 apps. We intentionally shape the same '
        'original string against each measured rail, not reconstructed cell contents. This isolates layout from '
        'lost combining marks, style runs and cursor policy. Single clusters do not cover ligatures between cells, '
        'bidirectional paragraphs, baseline mixing across lines or subjective legibility.</p>'
        + details('Actual font runs and natural advances · pixels', '\n'.join(runs))
    )


def section(data, table, bullets, details):
    bench = data['bench']
    sessions = data['sessions']
    resume = bench['resume']
    features = data['features']
    desktop = data['desktop']
    bridge = data['bridge']
    html = [
        '<h3>One terminal state, many viewers</h3>',
        '<p><strong>Keep the PTY and a canonical grid together.</strong> libghostty-vt led both '
        'ingestion tests and restored an in-flight escape sequence. Ship the width policy, grid '
        'size and ordered resize events with that state. A second emulator can show the same '
        'last line yet disagree on selection coordinates or history. These are shared engine '
        'experiments, not 15 separate frontend measurements.</p>',
    ]
    rows = []
    for engine, title in zip(ENGINES, NAMES):
        a, b = [bench[k]['engines'][engine] for k in ('diagnostics', 'scroll')]
        rows.append([title, f"{a['mib']:.2f}", f"{b['mib']:.2f}", f"{b['history']:,}",
                     f"{b['oldest']:,}", ' / '.join(f"{median(job['ns']) / 1e6:.1f}" for job in (a, b))])
    html.append(table(['Embedded library', 'GCC MiB/s', 'Log MiB/s', 'Log history', 'Oldest ID', 'Median ms · GCC / log'], rows))
    html.append(bullets([
        f"GCC 16.2.1 compiled and linked a generated C program with 16,384 intentional #warning lines; "
        f"the executable exited cleanly. Colored diagnostics normalized to CRLF plus a completion marker: "
        f"{bench['diagnostics']['bytes']:,} bytes. The second stream was 65,536 synthetic numbered rows "
        f"({bench['scroll']['bytes']:,} bytes, IDs start at zero). Every engine showed both end markers.",
        '80 × 24, 4 KiB writes, release Rust, five fresh terminals after one discarded pass. Time covers synchronous ingestion only, not compiler, process creation, grid readout, rendering or delivery. One busy Ryzen 7 5800X; use the raw samples for spread, not a fixed performance promise.',
        'A 10,000-line target is not a retention guarantee. Ghostty used an unlimited byte budget but still evicted in pages. Keep a separate ordered log if losing the oldest few dozen rows is unacceptable.',
    ]))
    html.append(details('Inspect the five timed samples · milliseconds', '\n'.join(
        f"{name:12} {engine:10} " + '  '.join(f'{t / 1e6:8.2f}' for t in bench[name]['engines'][engine]['ns'])
        for name in ('diagnostics', 'scroll') for engine in ENGINES)))

    html.append('<h3>Real PTYs · which redraws survive byte-at-a-time delivery?</h3>')
    rows, changed = [], []
    for name, case in sessions.items():
        labels = case['labels']
        hits = len(case['checked'])
        rows.append([name, f"{sum(case['bytes']):,}", ' → '.join(labels),
                     ' / '.join(str(hits - len(case['engines'][e]['miss'])) for e in ENGINES) + f' of {hits}',
                     *[f"{len(case['engines'][e]['fragmentDiff'])}/{len(labels)}" for e in ENGINES]])
        for e in ENGINES:
            item = case['engines'][e]
            if item['fragmentDiff'] or item['gridDiff'] or item['miss']:
                changed.append(f"{name} · {e}: byte split [{', '.join(item['fragmentDiff'])}] · "
                               f"vs Ghostty [{', '.join(item['gridDiff'])}] · missing markers [{', '.join(item['miss'])}]")
    html.append(table(['PTY', 'Bytes', 'Observed stages', 'Markers G / A / W', 'G changed', 'A changed', 'W changed'], rows))
    html.append('<p>G / A / W are the three libraries above, in order. Markers are literal text checkpoints on the stage-write pass. Changed means a different projection from that same engine when every byte is a separate write. The comparison includes sparse text and columns, cursor, alternate screen and history count, not styles, blank-cell attributes or glyphs. A difference can persist across stages; these are not independent failures.</p>')
    html.append(bullets([
        'Neovim 0.12.7 opened a fresh 180-line Unicode file. The Ghostty mouse encoder clicked cell (9,6); the editor reported line 6. Inserted a prefix at row 90, narrowed 96 × 26 → 53 × 13, widened to 104 × 31, forced redraw and quit without saving. All three showed the edit and left the alternate screen; at the narrow checkpoint WezTerm counted 13 history rows where the others counted zero.',
        'OMP 19.8.14 reached the startup UI with tools and session persistence disabled. Codex 0.174.0 moved its selection to the second sign-in choice with Down; no Enter. Gents CLI 1.0.0-rc8 echoed an unsubmitted directory name at setup. Gents emitted no additional bytes during either 1.8 s resize window: a preserved prompt is not evidence of an application repaint.',
        'Claude Code 2.1.358 rendered its offline connection failure and exited before resize. All four ran from fresh workspaces and homes, with a cleared environment in a network-isolated bubblewrap namespace. No login, model request, agent task or inference latency is claimed. Ghostty answered PTY queries during capture; the other engines replayed identical output, not their own handshakes.',
    ]))
    html.append(details('Locate the differing stages', '\n'.join(changed)))

    html.append('<h3>Width is part of the session protocol</h3>')
    width = data['width']
    def cell(case, e):
        def pair(mode):
            one, byte, equal = width[mode][case][e]
            return f"{one}/{byte}" + ('' if equal else '*')
        return pair('default') + ' → ' + pair('2027')
    html.append(table(['Cluster', *ENGINES], [[k, *[cell(k, e) for e in ENGINES]] for k in width['default']]))
    html.append('<p>Next marker column, whole write / one-byte writes, default → DEC 2027 requested. * means the projection differed, even when the column did not. Inputs: e + acute, U+754C, heart + VS16, woman–ZWJ–laptop, Japan flag, 1 + VS16 + keycap, Devanagari KA–virama–SSA and waving hand + medium skin tone. Ghostty’s mode changes widths; it does not make other libraries follow suit. WezTerm’s ZWJ moved the marker from 2 to 4 when split. Never split input into independently decoded strings.</p>')
    rows = []
    for e in ENGINES:
        r = data['reflow'][e]
        rows.append([e, ' → '.join(f'{x},{y}' for x, y in r['cursors']), str(r['history'][1]),
                     'yes' if r['retained'][1] else 'no', 'yes' if all(r['retained'][2:]) else 'no'])
    html.append(table(['Reflow', 'Cursor x,y · initial → narrow → back → append', 'Narrow history', 'All visible at 23', 'Restored + appended'], rows))
    html.append('<p>One 132-byte ASCII line, 12 rows, 80 → 23 → 80 columns, then append “!”. Alacritty moved four rows into history while narrow, not permanent data loss. A remote viewport needs a logical anchor, not only a screen-row offset.</p>')

    html.append(typography(data, table, details))

    def ms(key):
        return f'{median(resume[key]) / 1e6:.3f}'
    html.append('<h3>Join now, backfill later</h3>')
    html.append(bullets([
        f"Ghostty snapshot after the numbered stream: {resume['bytes'][0]:,} bytes; READY consumed {resume['readyBytes'][0]:,} and exposed {resume['readyHistory'][0]} of {resume['history'][0]:,} prior rows. Median encode / decode to READY / remaining {resume['pages'][0]} pages: {ms('encodeNs')} / {ms('readyNs')} / {ms('backfillNs')} ms. These are in-memory phases, not reconnect latency.",
        f"Cut inside U+754C after two UTF-8 bytes, with 4 KiB continuation tracking. Feed the last byte and ! before backfill. {sum(resume['sameProjection'])}/{len(resume['sameProjection'])} final joins matched the uninterrupted viewport, cursor, screen, history count and oldest row. This does not compare the middle of history.",
        f"Separate interrupted CSI probe: enter alternate screen over a placed Kitty image and stop inside CSI 3;. After restoring, 7H continued at the expected cell ({'matched' if features['snapshotCsi'] else 'different'}); switching back exposed {features['snapshotPixels']} decoded RGBA bytes with a placement, then {features['ghostAfterDelete']} after delete. SGR click state {'survived' if features['snapshotClick'] else 'changed'}. Same-build snapshots only.",
    ]))
    rows = []
    for name, r in data['mux'].items():
        rows.append([name, r['mouse'] or 'none', r['narrow'], r['joined'], f"{r['retained']:,}/3,000",
                     'yes' if r['away'] else 'no', 'yes' if r['loss'] else 'no', f"{r['reconnectBytes']:,}"])
    html.append(table(['Session reference', 'Pane click', 'Narrow', 'Join', 'Log IDs in dump', 'Detached update', 'After client kill', 'Redraw bytes'], rows))
    html.append('<p>tmux 3.8 (status off) and Zellij 0.46.1 (default bars, frames off) ran the same raw child, not a parser race. Their outer PTYs saw cell 9,6 and sizes 68 × 18 then 84 × 22. Zellij’s chrome consumed two rows and shifted the click. After explicit detach the child produced 100 lines and a unique marker. A clean client saw it; the full pane dump retained the numbered output. Then SIGKILL only that client, write another marker from the still-running child and attach a third PTY. Bytes are sampled through that marker and a quiet interval, not a network total. The session server never died.</p>')

    html.append('<h3>Parser support is not pixel support</h3>')
    html.append(f"<p>At 8 × 16 px per cell, Ghostty and WezTerm encoded the expected SGR press/release; Alacritty exposed click and SGR mode flags, not an end-to-end encoder here. A direct 2 × 2 Kitty RGBA image placed over 4 × 2 cells produced {features['ghostPixels']} stored bytes with a Ghostty placement. With Kitty explicitly enabled, WezTerm attached {features['wezImageCells']} cells, then {features['wezAfterDelete']} after delete; the separate SIXEL attached {features['wezSixelCells']}. Alacritty placed the following ‘ok’ at columns 0 and 1; this measures text recovery only.</p>")
    rows = []
    for key, label in [('vulkan', 'Vulkan · lavapipe'), ('cpu', 'CPU requested')]:
        r = data['rio'][key]
        def red_green(which):
            return f"{r[which]['red']:,} / {r[which]['green']:,}"
        rows.append([label, ' → '.join('×'.join(map(str, r[k])) for k in ('before', 'after')),
                     ','.join(map(str, r['click'])) if r['click'] else 'none', str(r['solo']['green']),
                     red_green('alt'), red_green('reverse'), f"{r['restore']['magenta']:,}"])
    html.append(table(['Rio / Sugarloaf', 'PTY resize', 'SGR press', 'SIXEL alone · green', 'Kitty first · R/G', 'SIXEL first · R/G', 'Restored magenta'], rows))
    html.append(bullets([
        'Built Rio 0.5.32 from source with its locked Sugarloaf, X11 frontend and dev profile. Two fresh private Xvfb servers; no hardware GPU. XTest clicked (131,156), then XResizeWindow changed 800 × 510 to 624 × 398. Both children saw SGR press and release. Each alternate-screen trial waited on the cyan barrier, sampled 250 ms later and returned to a magenta primary screen.',
        'Counted color-family pixels in the actual X window. A 20 × 20 red Kitty image scaled to 6 × 3 cells and a nonoverlapping 30 × 24 green SIXEL should be distinguishable. Both paths showed green alone. With both images, the Vulkan run lost the green signal in both send orders; CPU kept both. This narrows the discrepancy to mixed presentation on these paths, not blanket lack of SIXEL support. It does not identify the faulty layer or prove glyph fidelity.',
    ]))
    html.append('<h3>Portable cut for all 15 clients</h3>')
    html.append(f"<p>{desktop['bytes'][0]:,} deterministic bytes: synthetic compiler burst, carriage-return progress, alternate-grid edit, Unicode and primary-screen marker GENTRIX CUT OK. All three found it. At 80 × 24 the history counts were " + ' / '.join(str(desktop['engines'][e]['history'][0]) for e in ENGINES) + f" (G/A/W). The one-byte WezTerm replay lost the combining acute. Separately compiled Ghostty 1.0.2 and 1.1.0 matched on {sum(bridge['equal'])}/{len(bridge['equal'])} projections, including every retained text cell at 80 × 24 → 40 × 8 → 80 × 24 for whole and byte writes. This is a version control, not cross-version snapshot compatibility or a visual pass for any desktop client.</p>")
    html.append('<p><strong>Private desktop input.</strong> The optional views export records the same isolated '
                'workloads afresh, adds Vim 9.2.1453 alongside Neovim, and keeps meaningful primary or alternate '
                'frames, including clean multiplexer reattach. The compiler and log views use their first 4 KiB '
                'and their final states. Each tool has one plain-row sequence per engine with geometry and optional '
                'marker. Blank, exit and output-free resize stages are excluded. Text preserves gaps with a '
                'wide-character heuristic, not attributes, exact grapheme ownership, images or a live PTY. '
                'This export is disposable, not a committed recording.</p>')
    html.append(details('Replay commands, inputs and build limits',
        'From the repository root · x86-64 Arch Linux, recent glibc\n'
        'D=lab/desktop/engineering/terminals\n'
        'python3 "$D/cut.py" > /tmp/gentrix-cut.vt\n'
        'sha256sum /tmp/gentrix-cut.vt\n' + desktop['sha256'] + '\n\n'
        'OMP_BIN="$(command -v omp)" CODEX_BIN="$(command -v codex)" bash "$D/run.sh" > /tmp/terminal-study.json\n\n'
        '# Optional private views (also needs Vim 9.2.1453):\n'
        '(umask 077; d=$(mktemp -d); bash "$D/run.sh" --views > "$d/views.json" && echo "$d/views.json")\n\n'
        'Font control: pangocairo via pkg-config, Pango 1.59.0, Cairo 1.18.6, HarfBuzz 15.2.0, '
        'FreeType 2.15.0, Fontconfig 2.18.4, Noto Fonts 2026.12.01, Noto CJK 20240730 and Noto Color Emoji 20260924.\n'
        'Requires the pinned standalone x86-64 OMP and Codex binaries (hashes in run.sh), bash, bubblewrap with unprivileged namespaces, gcc/g++, Rust 1.100, Python 3.14, jq, curl, tar, bsdtar, pkg-config, Highway 1.4, X11/XTest development files, fonts, xkbcomp, xterm-256color, /usr/lib/lua/5.1, libevent, Vulkan loader and compatible Mesa/LLVM libraries. Use an executable absolute TMPDIR with several GiB free. Optional TERMINAL_TARGET is an absolute Cargo build cache.\n'
        'Only preparation needs network for pinned archives and locked crates. Arch packages are extracted, never installed. Applications see /usr, not personal profiles, and private /tmp, /proc and network. Capture bytes and app state are discarded. CLI art, output boundaries, startup latency and timings can change across runs. Do not pipe VT fixtures to a personal shell.'))
    return ''.join(html)
