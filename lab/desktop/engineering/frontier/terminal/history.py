"""Read all retained content via Ghostty's plain unwrapping formatter."""
import ctypes as c
from hashlib import sha256
from time import perf_counter_ns


SIZES = [(37, 30), (130, 44), (57, 36), (120, 40)]
ALT = b"\x1b[?1049h\x1b[2J\x1b[HALTERNATE   " + b"-" * 68 + b"   EDGE"
LEAVE = b"\x1b[?1049l"


def library(path):
    lib = c.CDLL(str(path))
    ptr, length, dim = c.c_void_p, c.c_size_t, c.c_uint16
    for name, result, *args in [
        ("headers", c.c_char_p), ("create", ptr), ("feed", None, ptr, ptr, length),
        ("resize", None, ptr, dim, dim), ("dump", length, ptr, ptr, length, ptr),
        ("release", None, ptr),
    ]:
        f = getattr(lib, name)
        f.restype, f.argtypes = result, args
    return lib


def records(over):
    # No trailing whitespace; ASCII, combining, wide and supplementary glyphs.
    # Vary phase at the margin, including width-two starts in the final column.
    for i in range(14000 if over else 1200):
        token = f"{i:05d}:" + "-" * (i % 11) + "Café界𝕏·"
        yield (token + ("0123456789界é𝕏" * (3 if over else 9)) + f":{i:05d}").encode()


def measure(lib, over):
    logical = b"\n".join(records(over))
    stream = logical.replace(b"\n", b"\r\n")
    p = lib.create()
    buf = c.create_string_buffer(len(stream) * 2)
    info = (c.c_size_t * 4)()

    def write(data):
        lib.feed(p, data, len(data))

    def frame(alt):
        n = lib.dump(p, buf, len(buf), info)
        assert bool(info[0]) == alt
        return buf[:n], list(info[1:])

    def compare(snapshot):
        data, (x, y, history) = snapshot
        suffix = logical.endswith(data) and bool(data)
        whole = data == logical or logical.endswith(b"\n" + data)
        result = dict(history=history, suffix=suffix, complete_start=whole,
                      complete_lines=data.count(b"\n") + int(whole), cursor=[x, y])
        if not suffix:
            result.update(first=data[:85].decode(), last=data[-85:].decode())
        return result

    times = []
    def cycle(alt):
        frames = []
        for cols, rows in SIZES:
            start = perf_counter_ns()
            lib.resize(p, cols, rows)
            times.append(round((perf_counter_ns() - start) / 1000, 1))
            current = frame(alt)
            if alt:
                text, (_, _, history) = current
                frames.append(dict(history=history, bytes=len(text), edge=b"EDGE" in text))
            else:
                frames.append(compare(current))
        return frames

    try:
        start = perf_counter_ns()
        write(stream)
        feed_ms = round((perf_counter_ns() - start) / 1e6, 3)
        before = frame(False)
        baseline = compare(before)
        assert baseline["suffix"] and (over or before[0] == logical), baseline
        assert b"EDGE" not in before[0]
        write(ALT)
        alternate = frame(True)
        assert alternate[0] == ALT.split(b"\x1b[H")[1] and alternate[1][-1] == 0
        write(LEAVE)
        assert frame(False) == before
        primary = cycle(False) + cycle(False)
        prior = frame(False)
        write(ALT)
        alt = cycle(True)
        write(LEAVE)
        restored = frame(False)
        write(b"!")
        marked = frame(False)[0]
        return dict(feed_ms=feed_ms, stream_bytes=len(stream),
                    input_sha256=sha256(logical).hexdigest(),
                    initial_retained_sha256=sha256(before[0]).hexdigest(),
                    baseline=baseline, primary=primary, static_restore=True,
                    alternate=alt, restored=compare(restored),
                    restore_text=prior[0] == restored[0], restore_frame=prior == restored,
                    appended=marked == prior[0] + b"!", marked_tail=marked.split(b"\n")[-1].decode()[-90:],
                    resize_us=times)
    finally:
        lib.release(p)


def run(path):
    lib = library(path)
    result = {"headers": lib.headers().decode(), "sizes": SIZES}
    for key, over in [("wrapped", False), ("overflow", True)]:
        attempts = [measure(lib, over) for _ in range(3)]
        samples = [dict(feed_ms=a.pop("feed_ms"), resize_us=a.pop("resize_us")) for a in attempts]
        assert attempts[0] == attempts[1] == attempts[2]
        result[key] = dict(**attempts[0], samples=samples)
    return result
