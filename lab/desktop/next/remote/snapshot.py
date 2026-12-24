"""Produce an offline Process Draft via Bay's trusted host adapter, not its registry files."""

import hashlib
import json
import os
import struct
import subprocess
import uuid
from pathlib import Path
from time import monotonic

COUNT = 150_000
WIDTH = 52
NAME = "transects.csv"
BAY = Path(__file__).resolve().parents[5] / "bay/target/release/bay"


def record(index):
    ridge = ("Windward", "Leeward", "Northern", "Southern")[index % 4]
    label = f"{index:06},{ridge} ridge {index:06},{1200 + index % 2300},"
    status = "Review" if index % 5 == 0 else "Clear"
    return f"{label + status:<{WIDTH - 1}}\n".encode("ascii")


def request(env, op, **args):
    # Protocol v1: hello, one request and empty input. Read all three reply frames.
    required = ["process_draft_offline", "batch", "transfer"]
    ident = str(uuid.uuid4())
    with subprocess.Popen(
        [env["binary"], "adapter"],
        cwd=env["HOME"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:

        def send(message):
            payload = json.dumps(message).encode()
            child.stdin.write(struct.pack(">BI", 1, len(payload)))
            child.stdin.write(payload)
            child.stdin.flush()

        def read(expected):
            kind, size = struct.unpack(">BI", child.stdout.read(5))
            assert kind == expected and size <= (65536 if kind == 1 else 8 << 20)
            frame = child.stdout.read(size)
            assert len(frame) == size
            return json.loads(frame) if kind == 1 else frame

        send({"major": 1, "required": required})
        hello = read(1)
        assert hello["major"] == 1 and set(required) <= set(hello["features"])
        send({"request": ident, "action": {"op": op, **args}})
        child.stdin.write(struct.pack(">BI", 2, 0))
        child.stdin.close()
        reply, data, error = read(1), read(3), read(4)
        assert child.wait(timeout=5) == 0 and reply["request"] == ident
        assert not error, (op, reply["state"], error[:120])
        return reply, data


def snapshot(root):
    started = monotonic()
    seed = root / "seed"
    seed.mkdir()
    digest = hashlib.sha256()
    with (seed / NAME).open("xb") as stream:
        for index in range(1, COUNT):
            row = record(index)
            stream.write(row)
            digest.update(row)
    last = record(COUNT)
    digest.update(last)
    env = {
        "binary": str(Path(os.environ.get("TRIAL_BAY", BAY)).resolve(strict=True)),
        "HOME": str(root),
        "BAY_HOME": str(root / "b"),
        "PATH": "/usr/bin:/bin",
    }

    def cli(*args):
        return (
            subprocess.check_output(
                [env["binary"], *args],
                env=env,
                cwd=root,
                stdin=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=15,
            )
            .decode()
            .strip()
        )

    cli("init")
    workspace = cli(
        "enroll",
        "survey",
        "--from",
        str(seed),
        "--quiesced",
        "--network",
        "off",
        "--yes",
    )
    info, _ = request(env, "inspect", workspace=workspace)
    target = info["target"]
    assert info["state"] == "ready" and target["workspace"] == workspace
    # The last row exists in the Draft only. Never forward the adapter pipe to a viewer.
    result, _ = request(
        env,
        "run",
        target=target,
        operation=str(uuid.uuid4()),
        task={
            "kind": "exec",
            "argv": [
                "/bin/bash",
                "-ec",
                'printf %s "$1" >> transects.csv',
                "survey",
                last.decode(),
            ],
            "limit": 1024,
            "timeout_ms": 5000,
        },
    )
    assert result["state"] == "exited" and result["receipt"]["code"] == 0, result[
        "state"
    ]
    assert (seed / NAME).stat().st_size == (COUNT - 1) * WIDTH
    info, _ = request(env, "inspect", workspace=workspace)
    target = info["target"]
    stale, refused = request(
        env,
        "download",
        target={**target, "generation": target["generation"] + 1},
        path=NAME,
    )
    assert stale["state"] == "stale" and not refused and not stale["bundle"]
    reply, data = request(env, "download", target=target, path=NAME)
    assert reply["state"] in ("ready", "collected") and reply["bundle"]["path"] == NAME
    (entry,) = reply["bundle"]["entries"]
    assert entry["kind"] == "file" and entry["path"] == ""
    assert entry["bytes"] == len(data) == WIDTH * COUNT
    assert entry["sha256"] == digest.hexdigest() == hashlib.sha256(data).hexdigest()
    path = root / NAME
    path.write_bytes(data)
    return path, {
        "rows": COUNT,
        "seed_rows": COUNT - 1,
        "bytes": len(data),
        "sha256": entry["sha256"],
        "draft_exec": result["state"],
        "wrong_generation": stale["state"],
        "download": reply["state"],
        "stage_ms": round((monotonic() - started) * 1000, 2),
    }
