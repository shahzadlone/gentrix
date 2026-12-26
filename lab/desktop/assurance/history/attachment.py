"""Disposable presentation brokers and a separate SQLite scrollback recorder."""

import os
import signal
import sys
from pathlib import Path
from subprocess import PIPE, Popen
from time import monotonic

from journal import DB, append, create, persist_live, records, recover
from stream import BLOCKED, CAPACITY, CHECKPOINTS, END, LIVE, WARM

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "resilience/interruption"))
from broker import (
    Host,
    Surface,
    command,
    connection,
    digest,
    event,
    ms,
    require,
    settled,
    type_line,
    wait_for,
)
from jobs import NEXT


def private():
    require(
        os.environ["DISPLAY"]
        == os.environ["GENTRIX_PRIVATE_DISPLAY"]
        in (":807", ":808"),
        "private display required",
    )


def freeze():
    signal.raise_signal(signal.SIGSTOP)
    raise RuntimeError("interrupted reader resumed")


def launch_jobs(term):
    wait_for(lambda: all("gentrix $" in g[0] for g in term.snapshot().grids), "shells")
    term.write(0, "python3 -B jobs.py receiver\r")
    term.write(1, "python3 -B stream.py\r")
    term.echo("")
    term.held(WARM)
    require(
        len(set(term.identities())) == 4 and min(term.identities()) > 1,
        "foreground jobs",
    )


def record(term, capacity, control):
    db = create()
    prev = 0
    for target in (*CHECKPOINTS, END):
        if prev == BLOCKED:
            wait_for(Path("detached").exists, "viewer death", 8)
        start = monotonic()
        if prev:
            Path(f"after-{prev}").touch()
        term.held(target)
        append(db, records(term, target, prev + 1), capacity)
        if target == END:
            require(db.in_transaction, "expected uncommitted tail")
            event(
                "dirty", ms=ms(start), sidecar=Path(str(DB) + "-journal").stat().st_size
            )
            freeze()
        if target == CHECKPOINTS[-1]:
            if control in ("hole", "overlap"):
                n = 1024 if control == "hole" else 12000
                require(
                    db.execute("DELETE FROM history WHERE n=?", (n,)).rowcount == 1,
                    "deletion control",
                )
            elif control == "damage":
                require(
                    db.execute("""UPDATE history SET line=substr(line,1,15)
                        || CASE substr(line,16,1) WHEN 'a' THEN 'b' ELSE 'a' END
                        || substr(line,17) WHERE n=1024""").rowcount
                    == 1,
                    "damage control",
                )
        db.commit()
        event("checkpoint", end=target, ms=ms(start), bytes=DB.stat().st_size)
        prev = target


def show(host, term, status, rows, caption, lines, test=lambda *_: True):
    fields = [
        "560",
        "Laptop    /    Ridgeline",
        "Local    /    Two terminals",
        "01   Receiver",
        "02   Stream",
        "",
        "",
        "History   /   " + status,
        *rows,
        *([""] * (10 - len(rows))),
        "Output   /   " + caption,
        *lines,
        "Terminal   /   foreground receiver",
        *term.line.split("\n"),
        "",
        "",
    ]
    host.paint(fields, (b"", b""))
    return settled(host.screen, test)


def page(rows, first):
    return [rows[n][:25] for n in range(first, first + 10)]


def first_view(host, term):
    rows = dict(records(term, WARM, 1))
    _, pixels = show(
        host,
        term,
        "Attached",
        ["Reading from the live PTY."],
        "Warm",
        page(rows, WARM - 9),
    )
    event(
        "attached", jobs=term.identities(), window=host.window.id, pixels=digest(pixels)
    )
    freeze()


def replacement(host, term, rows, stats, capture):
    missing = stats["missing"]
    status = "Gap in scrollback" if missing else "Complete stream"
    summary = [
        f"{len(rows):,} of {END:,} records available.",
        f"{stats['backfill']:,} older rows from disk.",
        "",
        "Up   /   Review history",
        "Down   /   Latest output",
        "",
        "Input stays separate from replay.",
    ]
    if missing:
        a, b = missing[0]
        review = [rows[n][:25] for n in range(max(1, a - 4), a)]
        review.append(f"[missing {a:06} - {b:06}]")
        review.extend(rows[n][:25] for n in range(b + 1, b + 11 - len(review)))
    else:
        review = page(rows, 1)
    prompt, tail = show(host, term, status, summary, "Latest", page(rows, END - 9))
    host.press("Up")
    _, early = show(
        host, term, status, summary, "Review", review, lambda _, p: p != tail
    )
    if capture:
        host.screen.grab(224, 60, 1120, 448).save("review.webp", lossless=True)
    host.press("Down")
    _, again = show(
        host,
        term,
        status,
        summary,
        "Latest",
        page(rows, END - 9),
        lambda _, p: p != early,
    )
    event(
        "review",
        jobs=term.identities(),
        latest=digest(tail),
        early=digest(early),
        returned=digest(again),
        marker=bool(missing),
    )
    type_line(host, term, "", NEXT)
    host.press("Return")
    term.write(0, "\r")
    wait_for(lambda: f"accepted > {NEXT}" in term.snapshot().line, "new input")
    Path(f"after-{END}").touch()
    term.held(LIVE)
    fresh = dict(records(term, LIVE, LIVE - 9))
    accepted, live = show(
        host,
        term,
        "Live",
        ["32 new records after recovery."],
        "Live",
        page(fresh, LIVE - 9),
        lambda a, b: a != prompt and b != again,
    )
    persisted = persist_live(term, stats["capacity"])
    event(
        "live",
        jobs=term.identities(),
        prompt=digest(accepted),
        output=digest(live),
        persisted=persisted,
    )


def main(term, role, name, packages, mode, control):
    private()
    term.sync()
    capacity = CAPACITY[mode]
    if role == "recorder":
        record(term, capacity, control)
        return
    if role == "initial":
        launch_jobs(term)
    else:
        term.held(END)
        term.echo("")
        start = monotonic()
        stats = {"capacity": capacity}
        rows = recover(term, capacity, stats)
        event("replay", **stats, ms=ms(start))
    screen = Surface()
    proc = Popen(
        command(name, Path(packages)),
        stdin=PIPE,
        stdout=PIPE,
        cwd=os.environ["HOME"],
        start_new_session=True,
    )
    event("presenter", pid=proc.pid)
    try:
        host = Host(screen, proc)
        if role == "initial":
            first_view(host, term)
        else:
            replacement(host, term, rows, stats, name == "slint")
    finally:
        proc.stdin.close()
        require(proc.wait(timeout=5) == 0, "presenter exit")
        screen.conn.close()
    event("closed")


if __name__ == "__main__":
    with connection(int(sys.argv[-2]), int(sys.argv[-1])) as terminal:
        main(terminal, *sys.argv[1:-2])
