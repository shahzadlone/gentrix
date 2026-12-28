"""What is still editable, what is still readable, and what has already gone?"""
from html import escape
from ...report import panels, read


REPLAY = '''# Checkout root. Short executable scratch path; no existing output directory.
set -euo pipefail
umask 077
s=$(mktemp -d)
t=lab/desktop/engineering/ownership/terminal
bash "$t/run.sh" "$s/proof"
# Alternatively supply all three pinned archives as argument 2.
# With a populated Cargo cache, set CARGO_NET_OFFLINE=true too.
cat "$s/proof/results.json"
printf 'Qt captures: %s/proof/images/\\n' "$s"'''


def chapter(table, figure, bullets):
    d = read('ownership/terminal')
    history, matrix, edges, native = (d[k] for k in ('history', 'matrix', 'edges', 'native'))
    cut, extreme = history['cut'], history['extreme']
    image = 'engineering/ownership/terminal/images/'

    def yes(ok):
        return 'yes' if ok else 'no'

    def live(key, label):
        r = history[key]
        copy = 'too large' if not r['saved_before'] else 'all input' if r['saved_input'] else 'suffix only'
        return [label, f"{r['before_bytes']:,} → {r['back_bytes']:,}", f"{r['complete_records']:,}",
                yes(r['whole']), yes(r['wide_input']), copy]

    columns = ['Budget · path', 'Live bytes before → back', 'Whole records', 'Intact start?', 'Full edit?', 'Saved copy']
    summary = table(columns, [live(k, label) for k, label in (
        ('cut', 'Keeper · 17'), ('reserve', 'Reserve · 17'), ('extreme', 'Keeper · 10 twice'),
        ('room', 'Reserve · 10 twice'), ('tight', 'Tight · 10 twice'))])
    lead = (f'<p><strong>Keep a separate, read-only copy before narrowing.</strong> A trip from 120 to 17 columns '
            f'and back cost {cut["before_bytes"]-cut["back_bytes"]:,} bytes of a 1,200-record log. The live pane now '
            f'began with <code>{escape(cut["first_selection"])}</code>, inside a record. A new controller retrieved '
            f'all {cut["before_bytes"]:,} bytes from the same keeper after the admission process was killed and '
            'replaced. No input was replayed. The old text is evidence, not a new editable screen.</p>'
            + figure(image+'archive.webp', 'Qt Widgets on a private X display. The selected first record no longer exists '
                     'in the live pane. A second process read it back from the clipboard.')
            + summary
            + '<p><strong>Keeper</strong> asks for 10,000 physical history rows with no byte ceiling. '
            '<strong>Reserve</strong> asks for 24,000 rows and 8 MiB. <strong>Tight</strong> keeps the 24,000 rows '
            'but cuts the byte budget to 1 MiB. “Full edit” requires the entire original log plus the next ! after widening. '
            'Each row uses both candidate patches. Neither patch increases capacity.</p>'
            '<p><strong>Decision:</strong> keep the two fixes under test. Offer a clearly dated copy before a risky '
            'resize, not automatic scrollback reconstruction. Do not raise every pane’s budget: extra rows helped '
            'this log, but the byte ceiling evicted other output sooner. Accessible ranges still need translation.</p>')
    paths = ('<p>The producer emits numbered UTF-8 records with combining marks, wide characters and supplementary '
             'scalars. Switch to the alternate screen (1049), resize the actual PTY and emulator together, return to '
             'primary and write one !. The two routes are 17 × 18 → 120 × 40 and 10 × 2 → 240 × 80 → 10 × 2 → 120 × 40. '
             'The second hits both ends of the keeper’s size range.</p>'
             f'<p>The 10-column route left {extreme["back_bytes"]:,} live bytes with the original budget. Both routes '
             'returned exact suffixes, but the starts were not record boundaries. The candidate appended correctly to '
             'each suffix. Stock 1.1.0 on the 17-column route returned the same suffix but overwrote part of it. '
             'A successful append does not mean earlier text survived.</p>'
             '<h3>What pressure changes</h3>'
             + table(columns, [live('pressure', 'Keeper · 17'), live('full', 'Reserve · 17')])
             + f'<p>14,000 shorter records, {history["full"]["source_bytes"]:,} bytes. Both budgets evicted text '
             'before the save. At 120 columns the reserve actually retained <em>less</em>: the byte ceiling mattered '
             'more than the line limit. After reflow it kept more. These are '
             '<a href="https://github.com/ghostty-org/ghostty/blob/vt-1.1.0/include/ghostty/vt/terminal.h#L2318-L2374">'
             'page-granular limits</a>, not reservations, process memory caps or promises about logical lines. '
             'The small byte budget also shows why an exact checkpoint may already be incomplete.</p>')

    def timing(key, label):
        row = history[key]
        return [label, ' → '.join(f'{n:,}' for n in row['pss_kib']), f"{row['freeze']['ns']/1e6:.2f}",
                '—' if row['read_ms'] is None else f"{row['read_ms']:.2f}",
                ' / '.join(f"{p['ms']:.2f}" for p in row['path'])]

    quota = d['quota']
    costs = ('<p>One keeper-owned slot per pane. On explicit request while primary is active, format retained '
             'plain text into at most 512 KiB. Tag that generation and PTY byte offset. A control client pulls '
             '16 KiB pages and decodes UTF-8 only after joining them. The ordinary view socket was refused. '
             'Switching to alternate could not replace the copy. A newer save expired the old ticket.</p>'
             + table(['Input · path', 'Owner PSS · KiB', 'Save ms', 'Pull ms', 'Resizes ms'], [
                 timing('cut', 'Keeper · 17'), timing('reserve', 'Reserve · 17'), timing('extreme', 'Keeper · 10 twice'),
                 timing('room', 'Reserve · 10 twice'), timing('pressure', '14k · keeper'), timing('full', '14k · reserve')])
             + '<p>Individual observations, not percentiles. Linux proportional set size before output, after output '
             'and after requesting the copy, before the separate 2 MiB diagnostic buffer. Save times include synchronous '
             'formatting on the keeper loop. Pull includes local socket transfer and decoding; resize includes the '
             'controller round trip, not painting. No disk writes in the keeper. A byte ceiling bounds the result, '
             'not the time to scan it. Do not run this on every drag event.</p>'
             f'<p>Exactly {quota["fit"]["bytes"]:,} ASCII bytes fit. At {quota["overflow"]["bytes"]:,} the keeper '
             'reported overflow, invalidated the previous handle and published no partial result; live output stayed '
             'intact. The existing 64 KiB PTY tail already had a gap even for 1,200 records. It is not a backup.</p>'
             '<p>This is a private, opt-in study command with one local controller role, not a durable archive. '
             'A dying keeper takes the slot with it. A new save supersedes it. A plain copy drops styles, trailing '
             'blanks and parser state. Never concatenate a historical copy with live output or send it to the shell. '
             'Require explicit retention and clearing controls before storing sensitive sessions.</p>')

    def vim(key, label):
        r = history[key]
        x, y = r['cursor']
        return [label, yes(r['live_input']), f'{y+1} : {x+1}', yes(r['appended']), yes(r['wide_input'])]

    app = history['vim']['app']
    editor = ('<p>After the 1,200 records, launch a fresh Vim on the same slave. Check the visible status and last '
              'file row, not only the requested size. Each VimResized event wrote its own dimensions. Type '
              '<code>iDraft-</code>, Escape and <code>:wq</code>. All three edited files matched byte for byte. '
              'The producer then writes ! with no prompt, newline or corrective motion.</p>'
              + table(['Vim size', 'Status read from keeper', 'Last file line'], [
                  [' × '.join(map(str, f['size'])), f['status'], f['last']] for f in app['frames']])
              + table(['After Vim', 'Log intact?', 'Row : col', 'Exact append?', 'After widening?'], [
                  vim('vim_stock', 'Published · keeper'), vim('vim', 'Both fixes · keeper'),
                  vim('vim_room', 'Both fixes · reserve')])
              + '<p>One-based position on return. The saved file and the next terminal edit are different checks. '
              'An intact file did not prevent stock from damaging the log. This editor run did not reproduce the '
              'out-of-view target below; a separate PTY producer puts the cursor there deliberately.</p>')

    def score(arm, label):
        rows = [r for group in matrix[arm].values() for r in group]
        return [label, str(len(rows)), *(str(sum(r[k] for r in rows)) for k in ('cell','copied','selection','wide'))]

    example = matrix['cursor']['gap'][1]
    writes = sum(r['separate_writes'] for group in matrix['candidate'].values() for r in group)
    cells = (table(['1.1.0', 'Trials', 'Target', 'Plain copy', 'VT selection', 'Wide copy'], [
        score('published', 'Published'), score('cursor', '+ Cursor'), score('candidate', '+ Cursor and copy')])
        + f'<p>Each arm used {writes:,} separate one-byte PTY transfers across 15 fresh sessions. Wait for the keeper '
        'offset after every byte, including each piece of UTF-8 and the 1049 transitions. Check physical rows and '
        'cluster widths from grid-v1, the full unwrapped formatter, and a separate inclusive Ghostty selection with '
        'fresh endpoints. Grow to 120 × 40 and compare again. No normalization.</p>'
        + '<p>At each of 17, 23 and 43 columns: a real blank then a jump to column 85; two hard blank lines; '
        'a split wide character with supplementary CJK and a variation selector; stacked combining marks at the edge; '
        'and writing 文 with one cell left. At 23 columns the cursor fix alone reached the right cell but the '
        f'selection contained {example["selected"].count(" ")-1} gap spaces and two extra line breaks. The formatter '
        'patch kept all 81 spaces without removing the real blank.</p>'
        + figure(image+'gap.webp', 'The actual Qt selection, not the physical grid. The first blank is intentional. '
                 'The long highlight on the last line is horizontal space.'))

    def bounds(pair):
        return f'[{pair[0]}, {pair[1]})'

    ranges = (f'<p>In a read-only Qt {native["gap"]["qt"]} QPlainTextEdit, select known boundaries in the actual '
              'keeper text. Send Ctrl+C to the widget. Read the X clipboard in a second process. Compare the '
              'QAccessible text interface and ask AT-SPI for its selection, then read that exact range. Finally '
              'repeat the bus read with offsets counted as Unicode scalars.</p>'
              + table(['Selection', 'Clipboard bytes', 'Qt / bus range', 'Scalars', 'Bus read', 'Scalar read'], [
                  [name, f"{r['selected_bytes']} · {yes(r['clipboard'])}", bounds(r['atspi_selection']),
                   bounds(r['scalars']), yes(r['atspi_range']), yes(r['atspi_scalars'])]
                  for k, name in [('archive','Lost first record'), ('fragment','Partial live head'), ('gap','Hard blank + gap'),
                                  ('split','Wide split'), ('marks','Stacked marks'), ('clip','Before clipping'),
                                  ('displaced','Old edit target')] for r in [native[k]]])
              + '<p>Zero-based half-open ranges. The bus returned Qt’s UTF-16 positions. Applying scalar offsets '
              'to the wide split omitted 葛 and its supplementary variation selector. A byte, a terminal column, a '
              'scalar and a UTF-16 unit are not interchangeable. Keep a mapping per immutable revision and test with '
              'real readers before adoption. No user drag, speech, IME, font coverage or Wayland claim.</p>')

    limits = (table(['Primary before 1049', 'Latched warning', 'Next write', 'Correct?', 'After widening?'], [
        [label, ', '.join(r['warnings']) or 'none', r['changed'], yes(r['edit']), yes(r['wide'])]
        for k, label in [('clip','49 X · wrap off'), ('clip_grow','Same · grow before leaving'), ('short','12 X · wrap off'),
                         ('early','49 X · wrap restored early'), ('row0','Edit row-0000'), ('row21','Edit row-0021'),
                         ('row22','Edit row-0022'), ('row39','Edit row-0039'), ('grow','Edit row-0000 · grow first')]
        for r in [edges[k]]])
        + '<p>Resize to 23 × 18 while alternate is active. Restore wrap before leaving. For a row edit, position '
        'on the first digit of a numbered record. All nine original copies remained exact. No warning repairs a cell.</p>'
        + bullets([
            f'Clipping risk: width shrank with wrap off. {edges["clip"]["before"]} X became {edges["clip"]["back"]}; ! replaced the last X. The short line is a deliberate false positive.',
            'Displacement risk: the tracked cell under the cursor left the active grid. Widening before leaving still edited the wrong record. The 10-column reserve run also raised this warning but appended correctly. A tracked cell is not an insertion point.',
            'Truncation: a tracked first cell stopped resolving. Keep the warning even after a grow. Check before the save as well as after each resize; label the leading fragment uncertain.',
            'Copy too large: explicitly say there is no checkpoint. Do not show an older version as current.'
        ]) + '<p>The producer pauses at known boundaries. The first pin is placed before the workload and the edit pin '
        'at save time, not inferred from arbitrary application bytes. In-place rewrites and earlier unobserved loss '
        'are not covered. No warning is not proof of fidelity.</p>')
    replay = (f'<details><summary>Replay the keeper, PTY and private desktop checks</summary>'
              f'<p>Linux x86-64 with pidfds, Bash, GNU core tools, curl, tar, gzip, xz, patch, cc, C++20, pkg-config, '
              f'Rust 2024 toolchain and the keeper’s Cargo.lock dependencies. Python {escape(d["version"]["python"])}, '
              f'dbus-python, PyGObject with Atspi 2, tmux for the existing keeper harness, xterm-256color terminfo, '
              f'{escape(d["version"]["vim"])}. Qt 6 Widgets, Test, xcb and WebP plugins, Noto Sans, Mono and CJK, '
              'Xvfb, xauth, mcookie, xdpyinfo, dbus-run-session, /usr/lib/at-spi-bus-launcher and '
              '/usr/lib/at-spi2-registryd. The runner creates a private authenticated display, temporary homes and '
              'private buses; no desktop keyboard or clipboard access.</p>'
              '<pre><code>' + escape(REPLAY) + '</code></pre>'
              '<p>With VT_BUILDS unset, build.sh verifies SHA-256 for libghostty-vt 1.1.0 source, its dependency archive '
              'and Zig 0.17.1. ReleaseFast, baseline CPU, SIMD disabled. Apply saved-cursor.patch and plain-gap.patch '
              'cumulatively to private sources. Separate release keeper binaries, identical observation hooks. To reuse '
              'trusted builds, set VT_BUILDS to the parent of published/, cursor/ and candidate/ instead. The '
              'recorded run reused those three builds from the previous study. Nothing is installed. Across 66 '
              'fixtures, each starts a keeper, admission node and Bash on a real PTY. Bash execs the producer; '
              'the final plain text must survive exit and drainage. Native views load the measured bytes from temporary '
              'files, not a second emulator. Only measurements and two widget captures are exported.</p></details>')
    return (lead + panels('terminal-proof', [('History', paths), ('Limits & cost', costs), ('Vim', editor),
            ('Copy', cells), ('Native ranges', ranges), ('Warnings', limits)]) + replay)
