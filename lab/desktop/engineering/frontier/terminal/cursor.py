"""Distinguish cursor clipping during 1049 from ordinary primary reflow."""

import ctypes as c
import json
import sys

from history import ALT, LEAVE, library


def run(lib, width, record, policy):
    p = lib.create()
    try:
        buf = c.create_string_buffer(4096)
        info = (c.c_size_t * 4)()

        def write(data):
            lib.feed(p, data, len(data))

        def screen(alternate=False):
            n = lib.dump(p, buf, len(buf), info)
            assert bool(info[0]) == alternate
            return buf[:n]

        write(record)
        assert screen() == record
        initial = info[1]
        if policy != "primary":
            write(ALT)
            assert b"EDGE" in screen(True)
        if policy == "deferred":
            write(LEAVE)
        lib.resize(p, width, 40)
        if policy == "immediate":
            screen(True)
            write(LEAVE)
        before = screen()
        position = list(info[1:3])
        write(b"!")
        after = screen()
        lib.resize(p, 120, 40)
        wide = screen()
        return dict(
            start=initial,
            cursor=position,
            text_restored=before == record,
            appended=after == record + b"!",
            wide_ok=wide == record + b"!",
        )
    finally:
        lib.release(p)


def compare(path):
    lib = library(path)
    # Both prefixes occupy four terminal columns; the Unicode form also
    # exercises a combining accent, a wide glyph and a surrogate pair.
    rows = []
    for width in (23, 37, 57, 80):
        for columns in (width - 2, width - 1, width, width + 1, width + 9, 119):
            for text, prefix in [("ascii", "abcd"), ("unicode", "é界𝕏")]:
                record = (prefix + "X" * (columns - 4)).encode()
                results = {
                    k: run(lib, width, record, k)
                    for k in ("primary", "immediate", "deferred")
                }
                assert all(r["start"] == columns for r in results.values())
                rows.append(dict(width=width, columns=columns, text=text, **results))
    return rows


if __name__ == "__main__":
    print(json.dumps(compare(sys.argv[1]), indent=2))
