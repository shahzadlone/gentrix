"""A fixed terminal transcript delivered in blocks, never sampled from user terminals."""

import hashlib
import os
from contextlib import closing
from time import perf_counter_ns, process_time_ns

from workspace import CLIENTS, elapsed, open_db, transaction, view
from load import distribution, memory
from trial import disk

LINES = 131072
WIDTH = 128
CHUNK = 32768
GROUP = 16
TOTAL = LINES * WIDTH // CHUNK
KEEP = TOTAL // 4


def block(start):
    first = start * CHUNK // WIDTH
    lines = []
    for i in range(first, first + CHUNK // WIDTH):
        text = f"{i:06d} [worker-{i % 15:02}] build crate-{i % 307:03} object {i % 127:03} :: "
        text += hashlib.sha256(str(i).encode()).hexdigest()
        lines.append(text.ljust(WIDTH - 1) + "\n")
    chunk = "".join(lines)
    assert len(chunk) == CHUNK
    return chunk


class Segments:
    """Each group is a durable file. No manifest or per-line search index."""

    def __init__(self, directory):
        self.root = directory
        self.root.mkdir()

    def sync_directory(self):
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def append(self, batch):
        tmp = self.root / "staging"
        with tmp.open("xb") as f:
            for _, text in batch:
                f.write(text.encode())
            f.flush()
            os.fsync(f.fileno())
        tmp.rename(self.root / f"{batch[0][0]:04d}")
        self.sync_directory()

    def tail(self):
        with max(self.root.iterdir()).open("rb") as f:
            f.seek(-2 * CHUNK, os.SEEK_END)
            return f.read().decode()

    def verify(self, start):
        chunks = hashlib.sha256()
        count = 0
        for path in sorted(self.root.iterdir()):
            assert int(path.name) == start + count
            with path.open("rb") as f:
                while chunk := f.read(CHUNK):
                    assert len(chunk) == CHUNK
                    chunks.update(chunk)
                    count += 1
        assert count == TOTAL - start
        return chunks.hexdigest()

    def trim(self):
        for path in self.root.iterdir():
            if int(path.name) < TOTAL - KEEP:
                path.unlink()
        self.sync_directory()


class Inline:
    def __init__(self, db):
        self.db = db
        db.create("Chunk")

    def append(self, batch):
        with transaction(self.db):
            self.db.insert("Chunk", batch)

    def tail(self):
        with self.db.reading():
            chunks = self.db.rows("Chunk", "seq", TOTAL - 2, "ge")
        return "".join(row[1] for row in sorted(chunks))

    def verify(self, start):
        h = hashlib.sha256()
        with self.db.reading():
            chunks = self.db.rows("Chunk")
        assert len(chunks) == TOTAL - start
        for expected, (n, text) in enumerate(sorted(chunks), start):
            assert n == expected
            h.update(text.encode())
        return h.hexdigest()

    def trim(self):
        with transaction(self.db):
            assert self.db.trim(TOTAL - KEEP) == TOTAL - KEEP


def exercise(engine, kit, root, mode):
    path = root / mode
    initial = disk(path)
    data_hash, kept_hash = hashlib.sha256(), hashlib.sha256()
    stored, reads, cpu_ns = [], [], 0
    with closing(open_db(engine, kit, path)) as db:
        before = view(db, CLIENTS[0])
        history = Inline(db) if mode == "inline" else Segments(path / "history")
        baseline = memory()
        for first in range(0, TOTAL, GROUP):
            batch = [(n, block(n)) for n in range(first, first + GROUP)]
            for n, body in batch:
                raw = body.encode()
                data_hash.update(raw)
                if n >= TOTAL - KEEP:
                    kept_hash.update(raw)
            start, cpu = perf_counter_ns(), process_time_ns()
            history.append(batch)
            cpu_ns += process_time_ns() - cpu
            stored.append(elapsed(start))
        live, written = disk(path), memory()
        tail = batch[-2][1] + batch[-1][1]
    closed = disk(path)
    t = perf_counter_ns()
    with closing(open_db(engine, kit, path)) as db:
        assert view(db, CLIENTS[0]) == before
        reloaded_ms = elapsed(t)
        if mode == "inline":
            history.db = db
        for _ in range(7):
            start = perf_counter_ns()
            result = history.tail()
            reads.append(elapsed(start))
            assert result == tail
        assert history.verify(0) == data_hash.hexdigest()
        start = perf_counter_ns()
        history.trim()
        trim_ms = elapsed(start)
    after_trim = disk(path)
    with closing(open_db(engine, kit, path)) as db:
        if mode == "inline":
            history.db = db
        assert history.verify(TOTAL - KEEP) == kept_hash.hexdigest()
        assert view(db, CLIENTS[0]) == before
    return {"bytes": LINES * WIDTH, "lines": LINES, "batch_bytes": CHUNK * GROUP,
            "append_ms": round(sum(stored), 3), "append_cpu_ms": round(cpu_ns / 1e6, 3),
            "batch": distribution(stored), "tail_64k": distribution(reads), "reopen_active_ms": reloaded_ms,
            "baseline": baseline, "after_append": written, "initial": initial, "live": live,
            "closed": closed, "after_trim": after_trim, "trim_ms": trim_ms,
            "remaining_bytes": KEEP * CHUNK, "sha256": data_hash.hexdigest(), "kept_sha256": kept_hash.hexdigest()}
