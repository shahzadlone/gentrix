"""Disposable checkout service. Only two fixed fixture paths, no network listener."""

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Event, Lock
from time import monotonic_ns, sleep

ROWS, WIDTH, PAGE = 1_000_000, 64, 10
LOG = "survey.log"
PLAN = "field plan.txt"
PLACE = "ridge / west"
HALF_RTT = 0.040


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root)


def reading(i):
    return (
        f"{i:07}    station {i % 97:02}    {i * 113 % 4800:04} m    traverse {i % 13:02}".ljust(
            WIDTH - 1
        ).encode()
        + b"\n"
    )


def make_log(path):
    with path.open("xb") as stream:
        for start in range(0, ROWS, 1000):
            stream.write(b"".join(reading(i + 1) for i in range(start, start + 1000)))
    path.chmod(0o400)


def revision(blob):
    return sha256(blob).hexdigest()


def page(root, start):
    if not 0 <= start <= ROWS - PAGE:
        raise ValueError("outside fixture")
    with (root / LOG).open("rb", buffering=0) as f:
        info = os.fstat(f.fileno())
        blob = os.pread(f.fileno(), PAGE * WIDTH, start * WIDTH)
    if len(blob) != PAGE * WIDTH:
        raise ValueError("truncated page")
    # This fixture is immutable; identity on the wire is a digest of this page.
    return {
        "place": PLACE,
        "path": LOG,
        "start": start,
        "size": info.st_size,
        "bytes": len(blob),
        "rev": revision(blob),
        "lines": blob.decode().splitlines(keepends=True),
    }


def changes(root):
    before = git(root, "rev-parse", ":" + PLAN).strip().decode()
    blob = (root / PLAN).read_bytes()
    patch = git(root, "diff", "--no-ext-diff", "--no-color", "-U0", "--", PLAN)
    groups = []
    # Consume only the header marker: the preceding LF belongs to the selection.
    for chunk in re.split(rb"(?m)^@@ ", patch)[1:]:
        header, lines = chunk.split(b"\n", 1)
        a, count, b, added = re.match(
            rb"-(\d+),(\d+) \+(\d+),(\d+) @@", header
        ).groups()
        groups.append(
            {
                "old": int(a),
                "removed": int(count),
                "new": int(b),
                "added": int(added),
                "text": lines.decode(),
            }
        )
    return {
        "place": PLACE,
        "path": PLAN,
        "base": before,
        "rev": revision(blob),
        "hunks": groups,
    }


def select_range(view, index, recipient):
    selected = {key: view[key] for key in ("place", "path", "rev")}
    if view["path"] == LOG:
        if not 0 <= index <= PAGE - 3:
            raise ValueError("selection exceeds page")
        selected.update(
            page=view["start"],
            line=view["start"] + index + 1,
            count=3,
            text="".join(view["lines"][index : index + 3]),
        )
    else:
        selected.update(base=view["base"], **view["hunks"][index])
    return dict(selected, index=index, recipient=recipient)


def deliver(root, message, target):
    # Compare the proposal with a new read, not a cached preview or a line number.
    if message["path"] == LOG:
        live = page(root, message["page"])
    else:
        live = changes(root)
    expected = select_range(live, message["index"], target)
    if target != message["recipient"]:
        decision = "recipient changed"
    elif any(message.get(k) != expected.get(k) for k in ("rev", "base")):
        decision = "revision changed"
    elif message != expected:
        decision = "content changed"
    else:
        decision = "delivered"
    for lane in ["naive", "guarded"]:
        if lane == "naive" or decision == "delivered":
            with (root / f"{lane}-{target}.jsonl").open("a") as file:
                print(json.dumps(message), file=file)
    return {"decision": decision, "rev": live["rev"]}


def serve(root):
    lock = Lock()
    gates = {}

    def emit(**payload):
        with lock:
            print(json.dumps(payload, separators=(",", ":")), flush=True)

    def respond(req, gate):
        token = req["id"]
        sleep(HALF_RTT)
        op = req["op"]
        if op == "page":
            body = page(root, req["start"])
        elif op == "changes":
            body = changes(root)
        else:
            assert op == "send"
            body = None
        if gate:
            emit(id=token, queued=op, read=0 if body is None else body["bytes"])
            if not gate.wait(8):
                raise TimeoutError("release not received")
        if op == "send":
            body = deliver(root, req["message"], req["target"])
        sleep(HALF_RTT)
        emit(id=token, body=body, ready=monotonic_ns())

    pending = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for line in sys.stdin:
            req = json.loads(line)
            if "release" in req:
                gates.pop(req["release"]).set()
                continue
            gate = None
            if req.get("hold"):
                gate = gates[req["id"]] = Event()
            pending.append(pool.submit(respond, req, gate))
        for future in pending:
            future.result()


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
