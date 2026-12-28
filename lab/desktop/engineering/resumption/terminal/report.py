"""Do the cells, copied text and retained history agree after a resize?"""

from html import escape
from ...report import panels, read


REPLAY = '''# From checkout root. Use a short executable scratch path.
set -euo pipefail
umask 077
s=$(mktemp -d)
t=lab/desktop/engineering/resumption/terminal
bash "$t/run.sh" "$s/proof"
# Offline alternative: pass a directory of the three archives as argument 2.
cat "$s/proof/results.json"'''


def chapter(table, figure, bullets):
    data = read('resumption/terminal')
    matrix, edges = data['matrix'], data['edges']
    arms = ('published', 'cursor', 'candidate')
    gap = matrix['cursor']['saved']['example']
    fixed = matrix['candidate']['saved']['example']
    cut = edges['cut']

    def pair(arm, key):
        r = matrix[arm][key]
        return f"{r['target']} / {r['after']}"

    def scores(labels):
        return table(['48 widths each', 'Published', '+ Cursor', '+ Cursor & copy'], [
            [label, *(pair(arm, key) for arm in arms)] for key, label in labels
        ])

    gaps = scores([
        ('primary', 'Jump to col 85 · primary only'), ('saved', 'Same jump across 1049'),
        ('leading', 'Hard blank line, then jump on empty row'), ('literal', '81 typed spaces, not a jump'),
        ('padding', 'Empty row · wide write in last column'), ('hard', 'Two hard blank lines between words'),
    ])
    unicode = scores([
        ('marks', 'e + acute + dot below at edge'), ('extension_b', '𠀀 at edge · supplementary CJK'),
        ('variation', '葛 + U+E0100 at edge'), ('split', '𠀀 straddles cut; write 葛 + U+E0100'),
        ('last', 'One column left; write 文'),
    ])
    totals = []
    for arm, label in zip(arms, ('Published', '+ Cursor', '+ Cursor & copy')):
        rows = matrix[arm].values()
        totals.append([label, *(str(sum(r[k] for r in rows)) for k in ('cases', 'restored', 'target', 'after', 'wide'))])
    unicode += ('<p>First three rows end exactly at the new width. The next write is o with diaeresis and acute. '
                'Every marker entered the parser one byte at a time. We compared the complete sequence of code points '
                'at the expected cell, not the first scalar or a rendered glyph. Text comparisons use exact UTF-8, '
                'without normalization. These fixtures do not establish general grapheme, shaping or font coverage.</p>'
                '<h3>Both tables combined</h3>'
                + table(['1.1.0', 'Cases', 'Before write', 'Cell', 'Text', 'Text after widening'], totals)
                + '<p>Each run starts at 120 × 40. Except the primary control, switch to mode 1049, resize to one '
                'width from 20 through 67 at 18 rows, leave, read, write, read and grow to 120 × 40. The three '
                'text checks cover all retained plain text, not just the edited line. No cursor correction.</p>')

    def yes(value):
        return 'yes' if value else 'no'

    def history_row(key, label):
        item = edges[key]
        return [label, f"{item['before_lines']:,} → {item['back_lines']:,}",
                f"{item['before_bytes']:,} → {item['back_bytes']:,}", yes(item['whole']),
                yes(item['oldest_lost']), yes(item['published_appended']) + ' / ' + yes(item['appended'])]

    history = (f'<p><strong>A correct append can follow data loss.</strong> Just narrowing to 17 columns and returning '
               f'to 120 removed {cut["before_bytes"] - cut["back_bytes"]:,} bytes from a fully retained set. '
               f'The new first line begins <code>{escape(cut["head"][:9])}</code>, inside a record. '
               f'Only {cut["back_lines"] - 1:,} complete records follow. A count of lines alone would hide the cut.</p>'
               + table(['Input · widths', 'Lines before → back', 'Bytes before → back', 'Whole start?',
                        'Lost first cell?', 'Append · published / both fixes'], [
                   history_row('retained', '1,200 · 37 → 130 → 57'), history_row('cut', 'Same · 17 → 120'),
                   history_row('overflow', '14,000 · 37 → 130 → 57'),
               ])
               + '<p>All three builds returned identical text before the write on each history fixture. '
               'Each return was an exact, nonempty suffix of the retained input. Append means that entire suffix '
               'plus a literal exclamation mark. The two patched builds agreed even after growing back. '
               'The constructor requests 10,000 scrollback lines, no byte ceiling, plus 40 active rows. That is '
               'not a guarantee of 10,000 logical records. The 14,000-record case had already lost input before '
               'we placed its first-cell marker. Sizes: 37 × 30, 130 × 44, 57 × 36 or 17 × 18, 120 × 40.</p>')

    def row(key, label):
        r = edges[key]
        return [label, ' → '.join(e['saved'] for e in r['events']), r['touched'],
                yes(r['published_full']), yes(r['full'])]

    positions = ('<p>Fill 40 rows, place the cursor on the first digit (column 5), enter 1049, then shrink to '
                 '23 × 18. Every return kept all original text until the next write. Success here means editing '
                 'exactly one digit of the requested record, not appending.</p>'
                 + table(['Saved record', 'Tracked cell', 'After ! · both fixes', 'Exact edit · published', 'Exact edit · both fixes'], [
                     row('row0', 'row-0000'), row('row21', 'row-0021'), row('row22', 'row-0022'),
                     row('row39', 'row-0039'), row('row0grow', 'row-0000 · grow before return'),
                 ])
                 + '<p>When the cell moved into history, the saved position fell back to the active top left. '
                 'Growing to 120 × 40 before leaving did not undo it. This agrees with the '
                 '<a href="https://github.com/ghostty-org/ghostty/blob/vt-1.1.0/src/terminal/Screen.zig#L2295-L2323">'
                 'explicit fallback</a>. A read-only history location is not an editable active cell.</p>')

    def mode(key, label):
        r = edges[key]
        return [label, yes(r['clip_risk']), f"{r['before_bytes']} → {r['back_bytes']}",
                yes(r['published_full']), yes(r['full'])]

    modes = ('<p>Write X on primary, enter 1049, change DEC private mode 7 on alternate and resize to 23 × 18. '
             'Unless noted there are 49 characters. Wrap is back on before leaving. The final write is always !.</p>'
             + table(['Autowrap during resize', 'Risk flag', 'X before → back', 'Exact append · published', 'Exact append · both fixes'], [
                 mode('enabled', 'Always on'), mode('restored_early', 'Off → on before shrink'),
                 mode('restored_late', 'Off → on after shrink'), mode('disabled_grow', 'Off through shrink and grow'),
                 mode('short', 'Off · 12 characters'), mode('rows_only', 'Off · height only'),
             ])
             + '<p>The <a href="https://github.com/ghostty-org/ghostty/blob/vt-1.1.0/src/terminal/Terminal.zig#L5061-L5087">'
             'primary resize uses the current wrap mode</a>, even behind the alternate. Switching back too late '
             'lost 26 characters. The next byte overwrote the last X. The short line shows why the alert says '
             '“may clip” rather than “lost text.” Do not force a mode change on behalf of the application.</p>')
    policy = ('<p><strong>Separate host experiment.</strong> Immediately before a known 1049 entry, retain two '
              '<a href="https://github.com/ghostty-org/ghostty/blob/vt-1.1.0/include/ghostty/vt/grid_ref_tracked.h#L40-L82">'
              'tracked grid references</a>. Query them against their owning primary grid after each resize, even '
              'while alternate is active. Remember three warnings across the sequence:</p>'
              + bullets([
                  'First retained cell no longer resolves: mark the history boundary uncertain. Do not assume the first visible fragment is a complete record.',
                  'Cell under the saved cursor left the active area: do not promise edit continuity. A tracked cell cannot prove a blank insertion point or pending wrap survived.',
                  'Width decreased with autowrap off: warn of possible clipping. A return to the old width does not clear the warning.',
              ])
              + f'<p>Each of {len(edges)} boundary cases also ran without observation on each build. Cursor, '
              'history row count, text digests and touched row agreed in each pair. These warnings do not test '
              'arbitrary VT streams, nested saves, content rewritten in place or missed boundaries. No negative '
              'signal certifies fidelity. No PTY, clipboard, GUI, persistence or keeper integration in this trial.</p>')
    replay = ('<p>Linux x86-64, Bash, curl, sha256sum, GNU tar with gzip/xz, patch, cc and Python 3.14. '
              'The runner hashes the <a href="https://release.files.ghostty.org/libghostty-vt/1.1.0/libghostty-vt-1.1.0.tar.gz">'
              '1.1.0 source</a>, <a href="https://release.files.ghostty.org/libghostty-vt/1.1.0/libghostty-vt-1.1.0-deps.tar.gz">'
              'dependencies</a> and <a href="https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz">'
              'Zig 0.17.1</a>. Build ReleaseFast, baseline CPU, SIMD off. Separate prefixes and loader processes. '
              'Apply the continuity study’s saved-cursor.patch, then plain-gap.patch cumulatively. No installed '
              'library changes. Raw coordinates in JSON are zero-based.</p><pre><code>' + escape(REPLAY) + '</code></pre>')
    return (f'<p><strong>Right cell, wrong copy.</strong> At 23 columns, the earlier cursor fix put ! in row '
            f'{gap["cursor"][1] + 1}, column {gap["cursor"][0] + 1} after a jump from “gap” to column 85. '
            f'But the plain formatter returned {gap["narrow"].count(chr(10))} line breaks and '
            f'{gap["narrow"].count(" ")} spaces. The combined patch returned {fixed["narrow"].count(" ")} spaces '
            'and no break. Both read the same destination cell.</p>'
            '<p><strong>Cell / text</strong> counts correct next-write graphemes and exact unwrapped text immediately '
            'after that write. All builds use libghostty-vt 1.1.0. The first patch preserves a saved insertion '
            'point; the second changes only plain unwrapping.</p>' + gaps
            + '<p>The <a href="https://github.com/ghostty-org/ghostty/blob/vt-1.1.0/src/terminal/formatter.zig#L1295-L1372">'
            'blank-row shortcut</a> queued a newline even for a soft wrap. Count those empty cells as deferred '
            'spaces instead, excluding wide-character padding. Flush them only if text follows. Keep real blank '
            'lines. This targets nonrectangular plain text, not styled output, selection maps or terminal replay.</p>'
            + '<p><strong>Decision:</strong> propose the copy fix independently of the cursor fix. Keep resize live. '
            'Expose possible clipping, displaced edit positions and missing history separately. In one test the '
            'correct next byte followed a truncated record set even after returning to the original size.</p>'
            + panels('resumption-terminal', [('Unicode', unicode), ('History', history), ('Saved rows', positions),
                                              ('Wrap off', modes), ('Host warnings', policy), ('Replay', replay)]))
