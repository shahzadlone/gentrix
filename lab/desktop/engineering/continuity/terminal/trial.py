"""One library per process. Reuse the exact keeper constructor and frontier fixtures."""

import ctypes as c
from hashlib import sha256
import json
from pathlib import Path
import sys

from applications import live

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'frontier/terminal'))
import cursor
import history


def digest(data):
    return sha256(data).hexdigest()


class Screen:
    def __init__(self, lib, capacity=32768):
        self.lib = lib
        self.info = (c.c_size_t * 4)()
        self.buf = c.create_string_buffer(capacity)

    def __enter__(self):
        self.p = self.lib.create()
        return self

    def __exit__(self, *args):
        self.lib.release(self.p)

    def feed(self, data):
        self.lib.feed(self.p, data, len(data))

    def resize(self, cols, rows):
        self.lib.resize(self.p, cols, rows)
        self.lib.check_size(self.p, cols, rows)

    def frame(self, alt=False):
        n = self.lib.dump(self.p, self.buf, len(self.buf), self.info)
        assert bool(self.info[0]) == alt
        return self.buf[:n]

    def rows(self):
        n = self.lib.physical(self.p, self.buf, len(self.buf))
        return self.buf[:n].decode().split('\n')

    def state(self):
        return dict(cursor=list(self.info[1:3]), history=self.info[3], pending=self.lib.pending(self.p))


def original(lib):
    rows = []
    for width in (23, 37, 57, 80):
        for columns in (width - 2, width - 1, width, width + 1, width + 9, 119):
            for prefix in ('abcd', 'é界𝕏'):
                record = (prefix + 'X' * (columns - 4)).encode()
                control = cursor.run(lib, width, record, 'primary')
                arm = cursor.run(lib, width, record, 'immediate')
                assert control['appended'] and control['wide_ok'] and control['start'] == columns
                rows.append((width, columns, prefix, arm, control))
    return dict(cases=len(rows), primary_ok=len(rows),
                restored=sum(r['text_restored'] for *_, r, _ in rows),
                cursor_match=sum(r['cursor'] == p['cursor'] for *_, r, p in rows),
                appended=sum(r['appended'] for *_, r, _ in rows),
                widened=sum(r['wide_ok'] for *_, r, _ in rows),
                failed_lengths={str(w): sorted({n for width, n, _, r, _ in rows
                                                if w == width and not r['appended']})
                                for w in (23, 37, 57, 80)})


def challenges(lib):
    groups = {}

    def run(name, data, sizes, xy, *, save=False, before=None, expected=None, marker=b'!'):
        group = groups.setdefault(name, dict(cases=0, restored=0, cell_ok=0, next_ok=0, wide_ok=0,
                                             pending_start=0, pending_end=0, failed_widths=[]))
        with Screen(lib) as s:
            s.feed(data)
            initial = s.frame()
            if before is None:
                before = data
            if expected is None:
                expected = before + marker
            assert initial == before, (name, initial, before)
            group['pending_start'] += s.state()['pending']
            s.feed(b'\x1b7\x1b[H' if save else history.ALT)
            for size in sizes:
                s.resize(*size)
                s.frame(not save)
            s.feed(b'\x1b8' if save else history.LEAVE)
            restored = s.frame()
            state = s.state()
            s.feed(marker)
            after = s.frame()
            at_target = lib.codepoint(s.p, *xy) == ord(marker.decode())
            s.resize(120, 40)
            wide = s.frame()
            group['cases'] += 1
            group['restored'] += restored == before
            group['pending_end'] += state['pending']
            group['cell_ok'] += at_target
            group['next_ok'] += after == expected
            group['wide_ok'] += wide == expected
            if not at_target or restored != before or after != expected or wide != expected:
                group['failed_widths'].append(sizes[-1][0])
                group.setdefault('example', dict(sizes=sizes, **state, expected=expected.decode()[-96:],
                                                 actual=after.decode()[-96:]))

    for w in range(20, 68):
        target = [(w, 18)]
        def xy(column, row=0):
            return column % w, row + column // w

        run('at_new_edge', b'A' * w, target, xy(w))
        run('pending_ascii', b'B' * 120, target, xy(120))
        run('pending_wide', b'C' * 118 + '界'.encode(), target, xy(120))
        run('wide_split', (('D' * (w - 1)) + '界é𝕏文').encode(), target, (6, 1), marker='文'.encode())
        run('cycle', ('é界𝕏' + 'E' * 85).encode(), [(37, 12), (133, 45), *target], xy(89))
        run('blank_gap', b'gap\x1b[85G', target, xy(84), before=b'gap', expected=b'gap' + b' ' * 81 + b'!')
        run('decsc', b'F' * 79, target, xy(79), save=True)
        line = b'G' * 110
        run('overwrite', line + b'\x1b[78G', target, xy(77), before=line, expected=line[:77] + b'!' + line[78:])
        # Fill the viewport, scroll up, and leave the insertion point on the last row.
        lines = [f'row-{i:04}'.encode() for i in range(80)] + [b'H' * 83]
        run('bottom', b'\r\n'.join(lines), target, (83 % w, 17), before=b'\n'.join(lines))
        run('region', b'\x1b[2;8r\x1b[8;1Hleft\r\nbottom\r\n' + b'I' * 83, target, xy(83, 7),
            before=b'\n' * 5 + b'left\nbottom\n' + b'I' * 83)
    return groups


def boundaries(lib):
    # Neither a clipped screen nor a position now in history is an active
    # reflowable cursor. Record the behavior, not a promise for these modes.
    # Control for the copy discrepancy in blank_gap, without entering 1049.
    mismatch = []
    for width in range(20, 68):
        with Screen(lib) as s:
            s.feed(b'gap\x1b[85G')
            s.resize(width, 18)
            s.feed(b'!')
            assert lib.codepoint(s.p, 84 % width, 84 // width) == ord('!')
            if s.frame() != b'gap' + b' ' * 81 + b'!':
                mismatch.append(width)
    limits = dict(primary_gap_text_mismatch=mismatch)
    for name, data, mode, reset in [
        ('wrap_disabled', b'X' * 49, b'\x1b[?7l', b'\x1b[?7h'),
        ('outside_active', b'\r\n'.join(f'row-{i:04}'.encode() for i in range(40)) + b'\x1b[1;5H', b'', b''),
    ]:
        with Screen(lib) as s:
            s.feed(data)
            before = s.frame()
            s.feed(history.ALT + mode)
            s.resize(23, 18)
            s.feed(reset + history.LEAVE)
            restored = s.frame()
            state = s.state()
            s.feed(b'!')
            limits[name] = dict(**state, restored=restored == before,
                                touched_row=next(row for row in s.rows() if '!' in row))
    return limits


def retained(lib, over):
    logical = b'\n'.join(history.records(over))
    with Screen(lib, 2 * len(logical)) as s:
        s.feed(logical.replace(b'\n', b'\r\n'))
        before = s.frame()
        assert logical.endswith(before) and (over or before == logical)
        first = s.state()
        s.feed(history.ALT)
        for size in [(37, 30), (130, 44), (57, 36)]:
            s.resize(*size)
            s.frame(True)
            assert not s.state()['history']
        s.feed(history.LEAVE)
        after = s.frame()
        state = s.state()
        s.feed(b'!')
        marked = s.frame()
        s.resize(120, 40)
        wide = s.frame()
        return dict(input_bytes=len(logical), source_sha256=digest(logical),
                    before=first, restored=state, input_lines=logical.count(b'\n') + 1,
                    initial_bytes=len(before), restored_bytes=len(after), retained_sha256=digest(after),
                    same_text=before == after, nonempty_suffix=bool(after) and before.endswith(after),
                    whole_start=after == logical or logical.endswith(b'\n' + after),
                    first_fragment=after.split(b'\n', 1)[0].decode()[:35],
                    restored_lines=after.count(b'\n') + 1, appended=marked == after + b'!',
                    widened=wide == after + b'!')


def main(path):
    lib = history.library(path)
    for name, result, *args in [
        ('pending', c.c_bool, c.c_void_p),
        ('codepoint', c.c_uint32, c.c_void_p, c.c_uint16, c.c_uint16),
        ('physical', c.c_size_t, c.c_void_p, c.c_void_p, c.c_size_t),
        ('check_size', None, c.c_void_p, c.c_uint16, c.c_uint16),
    ]:
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    return dict(version=lib.headers().decode(), frontier=original(lib), challenges=challenges(lib),
                boundaries=boundaries(lib), wrapped=retained(lib, False), overflow=retained(lib, True),
                apps={name: live(name, Screen(lib)) for name in ('vim', 'less')})


if __name__ == '__main__':
    print(json.dumps(main(sys.argv[1]), ensure_ascii=False, indent=2))
