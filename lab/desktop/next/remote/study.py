"""Measure actual viewport, input and transfer paths on the private lab displays."""

import json
import os
import sys
import tempfile
from pathlib import Path
from time import monotonic, sleep

from PIL import ImageChops
from snapshot import COUNT, NAME, WIDTH, record, snapshot
from transfer import transfer
from wire import ROWS, network

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "selection"), str(HERE.parents[1] / "integrated")]
from measure import Surface, cpu_sample
from presenter import CLIENTS, presenter
from trial import elapsed, resources, until


def viewport(rows, selection, message):
    return (
        "\t".join(
            [
                str(selection),
                f"Gentrix   /   Bay snapshot   /   {NAME}                    {COUNT:,} rows",
                "Sample          Survey transect                 Height          Status",
                message,
                *rows,
                "↑↓  Select        PgUp / PgDn  Browse        End  Final row        Enter  Pin locally",
            ]
        )
        + "\n"
    )


def decode(meta, data, revision):
    assert meta["revision"] == revision and len(data) == ROWS * WIDTH
    lines = data.splitlines(keepends=True)
    assert len(lines) == ROWS
    rows = []
    for index, row in enumerate(lines, meta["start"] + 1):
        assert row == record(index)
        number, ridge, height, status = row.decode().strip().split(",")
        rows.append(
            f"{int(number):>7,}         {ridge:<31} {int(height):,} m         {status}"
        )
    return rows


def changed(screen, area, previous):
    until(
        lambda: ImageChops.difference(previous, screen.grab(*area)).getbbox(),
        "remote paint",
    )


def exercise(view, conn):
    screen = view.screen
    times = []
    for _ in range(3):
        start = monotonic()
        conn.send("ping")
        conn.expect("pong")
        times.append(elapsed(start))
    probes = conn.received
    glyphs = (20, 110, 85, 27)
    before = screen.grab(*glyphs)
    first = cpu_sample(view.proc.pid)
    start = monotonic()
    conn.send("page", seq=0, start=0, defer=False)
    reply, data = conn.receive()
    assert reply["status"] == "page" and reply["seq"] == reply["start"] == 0
    rows = decode(reply, data, conn.revision)
    first_reply = elapsed(start)
    sent = view.send(
        viewport(rows, 0, "Read only   /   offline Draft   /   12 rows loaded")
    )
    changed(screen, glyphs, before)
    first_row = elapsed(start)
    first_frame = conn.received - probes

    # Queue real key intents before the first round trip. Cancel the middle one.
    begin = monotonic()
    latest = 3
    for seq in range(1, latest + 1):
        view.key("Page_Down")
        conn.send("page", seq=seq, start=seq * ROWS, defer=True)
    conn.send("cancel", seq=2)
    conn.send("flush")
    local = []
    # Continue moving within the still-visible page while the later page travels.
    # Sample the actual highlight at 60 Hz deadlines, not an invented frame rate.
    for index, width in enumerate((1000, 1040, 1000, 960), 1):
        tick = monotonic()
        view.window.configure(width=width)
        view.key("Down")
        sent += view.send(
            viewport(rows, index, "Fetching next page   /   current rows retained")
        )
        sleep(max(0, tick + 1 / 60 - monotonic()))
        local.append(
            {
                "requested": width,
                "observed": view.window.get_geometry().width,
                "highlight": view.selected(index),
                "sample_ms": elapsed(tick),
            }
        )
    view.wait(4)
    cancelled = conn.expect("cancelled")["seq"]
    assert cancelled == 2
    replies, dropped, painted = [], [], []
    while True:
        reply, data = conn.receive()
        if reply["status"] == "drained":
            break
        assert reply["status"] == "page" and reply["start"] == reply["seq"] * ROWS
        replies.append(reply["seq"])
        if reply["seq"] != latest:
            dropped.append(reply["seq"])
            continue
        rows = decode(reply, data, conn.revision)
        before = screen.grab(*glyphs)
        sent += view.send(
            viewport(rows, 4, "Read only   /   newest page   /   altitude survey")
        )
        changed(screen, glyphs, before)
        painted.append(reply["seq"])
        newest = elapsed(begin)
    assert replies == [3, 1] and dropped == [1] and painted == [3]

    jump = monotonic()
    view.key("End")
    conn.send("page", seq=4, start=COUNT - ROWS, defer=False)
    reply, data = conn.receive()
    assert (
        reply["status"] == "page"
        and reply["seq"] == 4
        and reply["start"] == COUNT - ROWS
    )
    rows = decode(reply, data, conn.revision)
    sent += view.send(
        viewport(rows, ROWS - 1, "Read only   /   Draft-only final sample")
    )
    view.wait(ROWS - 1)
    last = elapsed(jump)
    ticks = cpu_sample(view.proc.pid)
    cpu = sum(ticks[p] - first[p] for p in ticks.keys() & first.keys())
    tree = resources(view.proc.pid)
    browsing_bytes = conn.received - probes
    view.key("Return")
    pin = {"row": reply["start"] + ROWS, "revision": reply["revision"]}
    denied = {}
    for op in ("edit", "execute", "disclose", "export"):
        conn.send(op, offset=0, length=1)
    conn.send("page", seq=5, start=0, defer=False, revision="old")
    for op in ("edit", "execute", "disclose", "export"):
        denied[op] = conn.expect("denied")["status"]
    denied["wrong_revision"] = conn.expect("changed")["status"]
    return rows, {
        "rtt_ms": times,
        "pin": pin,
        "first_reply_ms": first_reply,
        "first_row_ms": first_row,
        "newest_ms": newest,
        "end_ms": last,
        "resize": local,
        "cancelled": cancelled,
        "reply_order": replies,
        "discarded": dropped,
        "presented": painted,
        "local_frames_bytes": sent,
        "through_first_bytes": first_frame,
        "through_end_bytes": browsing_bytes,
        "requests_bytes": conn.sent,
        "responses_bytes": conn.received,
        "controls": denied,
        "memory": tree,
        "cpu_ms": round(1000 * cpu / os.sysconf("SC_CLK_TCK"), 1),
    }


def journey(app, screen, connect, out, revision, root):
    loading = viewport([" "] * ROWS, 0, "Opening snapshot   /   read only")
    with presenter(screen, app, loading) as view:
        with connect() as conn:
            rows, result = exercise(view, conn)
        footer = (20, 542, 800, 44)

        def progress(message):
            before = screen.grab(*footer)
            view.send(viewport(rows, ROWS - 1, message))
            changed(screen, footer, before)

        pin = result["pin"]
        assert pin["row"] == COUNT and pin["revision"] == revision
        progress(
            f"Pinned   /   row {pin['row']:,}   /   revision {pin['revision'][:12]}   /   no sharing"
        )
        # Kill the serving connection with a read outstanding, leaving the visible
        # rows cached. Neither a provider failure nor a retry may move the pin.
        visible = screen.grab(20, 110, 810, 420)
        with connect(fault="disconnect") as lost:
            view.key("Page_Up")
            lost.send("page", seq=5, start=COUNT - 2 * ROWS, defer=False)
            assert lost.reader.read(1) == b""
        progress("Disconnected   /   last page retained   /   actions paused")
        assert visible == screen.grab(20, 110, 810, 420)
        with connect() as fresh:
            fresh.send("page", seq=6, start=COUNT - ROWS, defer=False)
            message, payload = fresh.receive()
            assert message["seq"] == 6 and message["start"] == COUNT - ROWS
            assert decode(message, payload, pin["revision"]) == rows
            result["reopen_bytes"] = fresh.received
        progress("Reconnected   /   same revision and rows   /   still read only")
        destination = root / app
        destination.mkdir()
        result["transfer"] = transfer(connect, pin["revision"], destination, progress)
        if os.environ["GENTRIX_BACKEND"] == "gpu":
            screen.grab(0, 0, 960, 644).save(out / f"{app}.webp", lossless=True)
        return result


def main(out):
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        raise RuntimeError("use integrated/measure.sh --remote")
    screen = Surface()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        path, source = snapshot(root)
        clients = {}
        order = CLIENTS if os.environ["GENTRIX_BACKEND"] == "gpu" else reversed(CLIENTS)
        with network(path, source["sha256"]) as connect:
            for app in order:
                clients[app] = journey(
                    app, screen, connect, out, source["sha256"], root
                )
                print(
                    app,
                    clients[app]["rtt_ms"],
                    clients[app]["transfer"]["status"],
                    flush=True,
                )
    screen.conn.close()
    results = {"source": source, "clients": clients}
    (out / "results.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
