"""One 1.1.0 build per process. Check complete text and the actual written cell."""

from contextlib import contextmanager
import ctypes as c
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'continuity/terminal'))
from trial import Screen, history

ALT, LEAVE = history.ALT, history.LEAVE
OFF, ON = b'\x1b[?7l', b'\x1b[?7h'


def library(path):
    lib = history.library(path)
    ptr, dim = c.c_void_p, c.c_uint16
    for name, result, *args in [
        ('pending', c.c_bool, ptr), ('check_size', None, ptr, dim, dim),
        ('physical', c.c_size_t, ptr, ptr, c.c_size_t),
        ('read_cell', c.c_size_t, ptr, dim, c.c_uint32, ptr, c.c_size_t),
        ('wrap_mode', c.c_bool, ptr), ('track', ptr, ptr, c.c_bool),
        ('location', c.c_int, ptr), ('ghostty_tracked_grid_ref_free', None, ptr),
    ]:
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    assert lib.headers() == b'1.1.0'
    return lib


def cell(s, x, y):
    # vt_text uses SCREEN coordinates, not the active grid.
    text = (c.c_uint32 * 32)()
    count = s.lib.read_cell(s.p, x, s.state()['history'] + y, text, len(text))
    return ''.join(map(chr, text[:count]))


def matrix(lib):
    groups = {}

    def run(key, data, before, after, marker, x, y, *, primary=False):
        row = groups.setdefault(key, dict(cases=0, restored=0, target=0, after=0, wide=0,
                                          failed_widths=[]))
        with Screen(lib) as s:
            s.feed(data.encode())
            assert s.frame() == before.encode(), (key, s.frame(), before)
            if not primary:
                s.feed(ALT)
            s.resize(w, 18)
            if not primary:
                s.frame(True)
                s.feed(LEAVE)
            restored = s.frame().decode()
            cursor = s.state()['cursor']
            # Split the new grapheme into single-byte fragments at the VT input.
            for b in marker.encode():
                s.feed(bytes([b]))
            narrow = s.frame().decode()
            value = cell(s, x, y)
            s.resize(120, 40)
            wide = s.frame().decode()
            checks = dict(restored=restored == before, target=value == marker,
                          after=narrow == after, wide=wide == after)
            row['cases'] += 1
            for name, ok in checks.items():
                row[name] += ok
            if not all(checks.values()):
                row['failed_widths'].append(w)
            if w == 23 or (not all(checks.values()) and 'failure' not in row):
                detail = dict(width=w, cursor=cursor, expected=[x, y], cell=value,
                              restored=restored, narrow=narrow, wanted=after, wide=wide)
                if w == 23:
                    row['example'] = detail
                if not all(checks.values()):
                    row.setdefault('failure', detail)

    for w in range(20, 68):
        for primary in (True, False):
            run('primary' if primary else 'saved', 'gap\x1b[85G', 'gap',
                'gap' + ' ' * 81 + '!', '!', 84 % w, 84 // w, primary=primary)
        # A real hard blank row must remain a break; the following empty
        # soft rows must instead count as horizontal distance.
        run('leading', 'top\r\n\r\n\x1b[85G', 'top', 'top\n\n' + ' ' * 84 + '!',
            '!', 84 % w, 2 + 84 // w)
        # Plain formatter trims trailing spaces until the marker arrives.
        run('literal', 'gap' + ' ' * 81, 'gap',
            'gap' + ' ' * 81 + '!', '!', 84 % w, 84 // w)
        run('hard', 'before\r\n\r\n\r\nafter', 'before\n\n\nafter',
            'before\n\n\nafter!', '!', 5, 3)
        for name, tail, cols in [('marks', 'e\u0301\u0323', 1), ('extension_b', '𠀀', 2),
                                  ('variation', '葛\U000e0100', 2)]:
            text = 'x' * (w - cols) + tail
            run(name, text, text, text + 'o\u0308\u0301', 'o\u0308\u0301', 0, 1)
        split = 'x' * (w - 1) + '𠀀e\u0301𝕏'
        run('split', split, split, split + '葛\U000e0100', '葛\U000e0100', 4, 1)
        # A two-cell glyph moves to the next row rather than consuming the last cell.
        text = 'x' * (w - 1)
        run('last', text, text, text + '文', '文', 0, 1)
        run('padding', f'\x1b[{w}G', '', ' ' * (w - 1) + '文', '文', 0, 1)
    return groups


@contextmanager
def watch(s):
    # Start on primary, immediately before a known 1049 boundary. An ordinary
    # tracked cell is NOT an insertion point. Latch loss, never predict success.
    first, saved = (s.lib.track(s.p, oldest) for oldest in (True, False))
    events = []
    cols = 120

    def resize(width, height):
        nonlocal cols
        wrap = s.lib.wrap_mode(s.p)
        s.resize(width, height)
        states = ['lost', 'history', 'active']
        events.append(dict(size=[width, height], wrap=wrap, clip_risk=not wrap and width < cols,
                           first=states[s.lib.location(first)], saved=states[s.lib.location(saved)]))
        cols = width

    try:
        yield resize, events
    finally:
        for pin in (saved, first):
            s.lib.ghostty_tracked_grid_ref_free(pin)


def warnings(events):
    return dict(clip_risk=any(e['clip_risk'] for e in events),
                anchor_left=any(e['saved'] != 'active' for e in events),
                oldest_lost=any(e['first'] == 'lost' for e in events))


def digest(b):
    return sha256(b).hexdigest()


def boundary(lib, stream, original, expected, sizes, mode=b'', reset=b'', observed=True):
    with Screen(lib, max(32768, len(stream) * 2)) as s:
        s.feed(stream)
        before = s.frame()
        assert before and original.endswith(before)
        events = []
        if observed:
            with watch(s) as (resize, events):
                s.feed(ALT + mode)
                for size in sizes:
                    resize(*size)
                    s.frame(True)
        else:
            s.feed(ALT + mode)
            for size in sizes:
                s.resize(*size)
                s.frame(True)
        s.feed(reset + LEAVE)
        back = s.frame()
        state = s.state()
        s.feed(b'!')
        after = s.frame()
        touched = next(row for row in s.rows() if '!' in row)
        s.resize(120, 40)
        wide = s.frame()
        # expected is the full input after the intended edit. Check the
        # retained suffix independently so an append cannot hide truncation.
        evidence = dict(cursor=state['cursor'], scrollback=state['history'],
                        restored=back == before, full=after == expected, widened=wide == expected,
                        appended=after == back + b'!', widened_append=wide == back + b'!',
                        touched=touched, before_bytes=len(before), back_bytes=len(back),
                        before_lines=before.count(b'\n') + 1, back_lines=back.count(b'\n') + 1,
                        suffix=bool(back) and before.endswith(back),
                        whole=original == back or original.endswith(b'\n' + back),
                        head=back.split(b'\n', 1)[0].decode()[:36],
                        hashes=dict(input=digest(original), before=digest(before), back=digest(back),
                                    after=digest(after), wide=digest(wide)))
        if observed:
            plain = boundary(lib, stream, original, expected, sizes, mode, reset, observed=False)
            assert plain == evidence, (plain, evidence)
            evidence.update(events=events, **warnings(events))
        return evidence


def edges(lib):
    data = {}
    lines = [f'row-{i:04}'.encode() for i in range(40)]
    for pos, grow in [(0, False), (21, False), (22, False), (39, False), (0, True)]:
        sizes = [(23, 18)] + ([(120, 40)] if grow else [])
        copy = lines.copy()
        copy[pos] = copy[pos][:4] + b'!' + copy[pos][5:]
        stream = b'\r\n'.join(lines) + f'\x1b[{pos+1};5H'.encode()
        data[f'row{pos}' + ('grow' if grow else '')] = boundary(
            lib, stream, b'\n'.join(lines), b'\n'.join(copy), sizes)
    for key, mode, reset, sizes, count in [
        ('enabled', b'', b'', [(23, 18)], 49),
        ('restored_early', OFF + ON, b'', [(23, 18)], 49),
        ('restored_late', OFF, ON, [(23, 18)], 49),
        ('disabled_grow', OFF, ON, [(23, 18), (120, 40)], 49),
        ('short', OFF, ON, [(23, 18)], 12),
        ('rows_only', OFF, ON, [(120, 18)], 49),
    ]:
        text = b'X' * count
        data[key] = boundary(lib, text, text, text + b'!', sizes, mode, reset)
    for over in (False, True):
        logical = b'\n'.join(history.records(over))
        stream = logical.replace(b'\n', b'\r\n')
        data['overflow' if over else 'retained'] = boundary(
            lib, stream, logical, logical + b'!', history.SIZES[:3])
        if not over:
            data['cut'] = boundary(lib, stream, logical, logical + b'!', [(17, 18), (120, 40)])
    return data


if __name__ == '__main__':
    lib = library(sys.argv[1])
    print(json.dumps(dict(matrix=matrix(lib), edges=edges(lib)), ensure_ascii=False))
