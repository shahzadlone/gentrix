"""Immediate resize, the saved cursor and the first write back on primary."""

from html import escape

from ...report import panels, read


REPLAY = '''# From the checkout root. Use a fresh directory on an executable filesystem.
set -euo pipefail
umask 077
s=$(mktemp -d)
lab/desktop/engineering/continuity/terminal/run.sh "$s/proof"
cat "$s/proof/results.json"
head -1 "$s/proof/zig-test.log"
printf 'Measured rows: %s/proof/images/vim.webp\\n' "$s"'''


def chapter(table, figure, bullets):
    data = read('continuity/terminal')
    arms = [data[k] for k in ('original', 'release', 'fixed')]
    names = ['1.0.2 · original', '1.1.0 · published', '1.1.0 · patched']
    fixed = arms[-1]
    groups = fixed['challenges']
    overflow, normal = fixed['overflow'], fixed['wrapped']

    def score(a, key):
        return sum(r[key] for r in a['challenges'].values())

    def point(app):
        x, y = app['cursor']
        return f'Row {y + 1}, col {x + 1} · ' + ('append' if app['appended'] else 'overwrite')

    compare = table(['VT library', 'Text back', 'Next write', 'After widening', 'Target cell'], [
        [name, f'{arm["frontier"]["restored"]}/48', f'{arm["frontier"]["appended"]}/48',
         f'{arm["frontier"]["widened"]}/48', f'{score(arm, "cell_ok")}/{score(arm, "cases")}']
        for name, arm in zip(names, arms)
    ])
    labels = [
        ('at_new_edge', 'Exactly fills the new width'), ('pending_ascii', 'Old edge · ASCII'),
        ('pending_wide', 'Old edge · wide glyph'), ('wide_split', 'Wide glyph at split; write 文'),
        ('cycle', 'Shrink, grow, shrink'), ('blank_gap', 'Jump to column 85 across blanks'),
        ('decsc', 'Save, move home, restore · ESC 7/8'), ('overwrite', 'Deliberate mid-line edit'),
        ('bottom', 'After scrolling at bottom'), ('region', 'After scrolling rows 2–8'),
    ]
    margins = (
        '<p>Target cell counts come from reading the actual grapheme at the predicted location. '
        'Each row tries all 48 widths from 20 to 67 at 18 rows; the starting grid is 120 × 40. '
        'The last column compares the <em>entire</em> unwrapped text immediately after the write.</p>'
        + table(['Case', '1.0.2', '1.1.0', 'Patched', 'Patched text'], [
            [label, *(str(a['challenges'][key]['cell_ok']) for a in arms), f'{groups[key]["next_ok"]}/48']
            for key, label in labels
        ])
        + f'<p>When the old line already filled 120 columns, the wrap was pending. The patch kept it pending at '
        f'{groups["pending_wide"]["pending_end"]} widths where the last cell still sat at the edge. '
        'Upstream already addressed <a href="https://github.com/ghostty-org/ghostty/pull/14458">live pending wrap</a> '
        'and <a href="https://github.com/ghostty-org/ghostty/pull/14478">repeated widening</a>. Neither handles '
        'a blank insertion point just beyond a newly full row. '
        f'After widening back to 120, {score(fixed, "wide_ok")}/{score(fixed, "cases")} full text comparisons passed.</p>'
    )
    apps = (
        '<p>Each build ran a fresh Vim and less on separate Linux PTYs. After 96 Unicode lines and an unfinished '
        'record, the app entered mode 1049. Resize the emulator and the PTY together: 120 × 40 → 37 × 19 → '
        '80 × 24 → 23 × 17. No key between changes. Vim logged each VimResized event; both programs displayed '
        'the expected status and new last file line. Quit normally. The parent on the slave wrote one literal '
        '<code>!</code> without a prompt, newline or cursor motion.</p>'
        + table(['After exit', 'Vim', 'less'], [[name, *(point(arm['apps'][key]) for key in ('vim', 'less'))]
                                               for name, arm in zip(names, arms)])
        + '<p>One-based positions before writing. Each return restored the full original text. '
        + ('The PTY output hashes matched across all three builds for each app. '
           if all(len({a['apps'][k]['tape_sha256'] for a in arms}) == 1 for k in ('vim', 'less')) else '')
        + 'This checks the library used by the keeper, not its process, the Qt renderer or an interactive shell redraw.</p>'
    )
    limits = (
        f'<p>For {normal["input_lines"]:,} numbered lines containing combining marks, wide glyphs and supplementary '
        f'characters, all {normal["initial_bytes"]:,} bytes survived 37 → 130 → 57 columns. Only the patched '
        'build appended correctly to this history and the overflowing one.</p>'
        + bullets([
            f'At the keeper fixture’s 10,000-line limit, {overflow["input_lines"]:,} input lines yielded '
            f'{overflow["initial_bytes"]:,} retained bytes before resizing. Only {overflow["restored_lines"]:,} lines '
            f'({overflow["restored_bytes"]:,} bytes) remained: an exact suffix. Report truncation separately from cursor success.',
            'A gap containing whole blank rows still exposes a copy discrepancy. At widths 20–42 the unwrapping formatter '
            'introduced line breaks. This also happened on primary alone with all three libraries. The marker was at the right cell; widening recovered the expected spaces.',
            'Two limits persist in all three builds. If the app disables autowrap during resize, 49 characters clip to 23. '
            'If a saved first-row position falls into history after shrinking 40 rows to 18, restoration goes to the active top left. '
            'The next write changed row-0022 to !ow-0022. Neither is an in-view, reflowable insertion point.',
        ])
    )
    replay = (
        '<p>Linux x86-64, recent Arch userspace with libhwy.so.1, Bash, curl, sha256sum, GNU tar, zstd, xz, patch, '
        f'cc, Python {escape(data["meta"]["python"])} with Pillow and WebP, fontconfig, Noto Sans and Noto Sans Mono, '
        f'xterm-256color terminfo, {escape(data["meta"]["vim"][0])} and {escape(data["meta"]["less"])}. '
        'No window system or credentials. The runner downloads hash-pinned Arch packages for the original, '
        'Zig 0.17.1 and the official 1.1.0 source and dependency archives. It builds both newer arms with '
        'ReleaseFast, baseline CPU and SIMD disabled, and runs the filtered Zig regression in the patched tree.</p>'
        '<pre><code>' + escape(REPLAY) + '</code></pre>'
        '<p>The first three score columns replay the original 48 cases: 23, 37, 57 and 80 columns; lengths '
        '−2, −1, exact, +1, +9 and 119 cells; ASCII or é界𝕏 prefix. All primary-only controls appended correctly. '
        'The additional 480 cases are independent. All measurements use the same C constructor and formatter. '
        'No production library replacement or public API change.</p>'
    )
    return (
        '<p><strong>Fix the saved insertion point, not the picture.</strong> A newer release alone still overwrote '
        '32 of 48 records. The candidate kept every next write in the original replay, without holding back '
        'the resize or sending an extra cursor command.</p>'
        + figure('engineering/continuity/terminal/images/vim.webp',
                 'After Vim exits at 23 columns, the next byte either breaks “verify” or follows “complete”. '
                 'Last three measured rows, typeset from the VT formatter, not a window screenshot.')
        + compare
        + '<p>First three scores: original replay. Last: a separate 48-width stress test. '
        'Mode 1049 saves the primary cursor while a full-screen program uses another screen. '
        '<a href="https://github.com/ghostty-org/ghostty/blob/vt-1.1.0/src/terminal/PageList.zig#L1796-L1820">'
        'The reflow code</a> preserves blank cells before the live cursor but clamps ordinary tracked positions. '
        'It treated the saved cursor as ordinary. The same distinction remained in '
        '<a href="https://github.com/ghostty-org/ghostty/blob/dfee099cf7a4b4f229bc9ecb1a258bc36c6f2a52/src/terminal/PageList.zig#L1796-L1820">'
        'the inspected main revision</a>. The patch gives both cursors insertion semantics; only the live cursor '
        'controls scrollback placement. Propose that change upstream. Keep it experimental until the limits below are addressed.</p>'
        + panels('continuity-terminal', [('Live programs', apps), ('Margins and scrolling', margins),
                                         ('What still fails', limits), ('Replay', replay)])
    )
