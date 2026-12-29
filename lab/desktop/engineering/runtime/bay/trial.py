"""Linux preview, private registries. No existing Bay registry, image or model."""

import hashlib
import json
import os
from pathlib import Path
import pty
import re
from select import select
import signal
import subprocess as sp
import sys
from time import monotonic
from uuid import uuid4

PIN = "06a9ce682ba4c29e5513a89f0cb953fa36f5d35c4c0c9473d27aa7c8d8f8fe71"


class Registry:
    def __init__(self, root, binary):
        self.root = root
        self.binary = binary
        root.mkdir(mode=0o700)
        for name in ("user", "run", "tmp"):
            (root / name).mkdir(mode=0o700)
        self.env = dict(
            HOME=root / "user",
            PATH="/usr/bin:/bin",
            LANG="C.UTF-8",
            TERM="xterm-256color",
            XDG_RUNTIME_DIR=root / "run",
            XDG_DATA_HOME=root / "user/data",
            XDG_CONFIG_HOME=root / "user/config",
            XDG_STATE_HOME=root / "user/state",
            TMPDIR=root / "tmp",
        )
        self.owner = self.call("init")

    def call(self, *args, denied=False):
        result = sp.run(
            [self.binary, *args],
            env=self.env,
            cwd=self.root,
            stdin=sp.DEVNULL,
            capture_output=True,
            text=True,
            timeout=25,
        )
        if denied:
            assert result.returncode > 0, args
            return result.stderr
        if result.returncode:
            raise RuntimeError(result.stderr[-800:])
        return result.stdout.strip()

    def query(self, *args):
        return json.loads(self.call(*args))

    def attach(self, command, pattern):
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.root)
            os.execve(self.binary, [self.binary, "open", "--id", "proof"], self.env)
        deadline = monotonic() + 10
        buf = b""

        def read():
            if not select([fd], [], [], max(0, deadline - monotonic()))[0]:
                raise TimeoutError(buf[-400:])
            try:
                return os.read(fd, 8192)
            except OSError as e:
                if e.errno == 5:
                    return b""
                raise

        try:
            buf = read()
            os.write(fd, command + b"\r")
            while not (matched := re.search(pattern, buf)):
                piece = read()
                if not piece:
                    raise AssertionError(buf[-400:])
                buf += piece
            os.write(fd, b"\x1d")
            while read():
                pass
            _, status = os.waitpid(pid, 0)
            pid = None
            assert os.waitstatus_to_exitcode(status) == 0
            return int(matched[1])
        finally:
            if pid:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            os.close(fd)


def run(out, binary):
    with binary.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == PIN
    src = Registry(out / "one", binary)
    dst = Registry(out / "two", binary)
    assert src.owner != dst.owner
    name = src.call(
        "enroll",
        "proof",
        "--empty",
        "--barrier",
        "process",
        "--network",
        "off",
        "--yes",
    )
    spec = src.query("status", "--id", "proof", "--json")
    assert (
        spec["id"] == name
        and spec["mode"] == "copy"
        and spec["network"] == "off"
        and spec["barrier"] == "process"
    )
    assert spec["binding"] is None and spec["phase"] == "stopped"
    try:
        pid = src.attach(
            b"localvalue=81; echo first-$$-$localvalue", rb"first-(\d+)-81"
        )
        phase = src.query("status", "--id", "proof", "--json")["phase"]
        assert phase == "detached"
        assert (
            src.attach(b"echo again-$$-$((localvalue+13))", rb"again-(\d+)-94") == pid
        )
    finally:
        if src.query("status", "--id", "proof", "--json")["phase"] != "stopped":
            src.call("stop", "proof")

    def batch(reg, name, cmd):
        return reg.call(
            "exec", name, "--", "/bin/bash", "-ec", 'test "$PWD" = /work/repo; ' + cmd
        )

    initial = batch(
        src,
        "proof",
        "echo seed-$((7*9)) > proof.txt; head -c 3200000 /dev/urandom > weight; sha256sum weight",
    )
    assert not (src.root / "proof.txt").exists()
    checkpoints = src.query("checkpoint", "verify", "--id", "proof", "--all")[
        "verified_points"
    ]
    assert checkpoints >= 2
    key = out / "key"
    archive = out / "backup.bay"
    arrival = out / "arrival.bay"
    src.call("keygen", key)
    src.call("export", "--id", "proof", "--key", key, "--out", archive)
    assert src.query("verify", "--key", key, archive)["projects"] == [name]
    with archive.open("rb") as f:
        fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
    transfer = str(uuid4())
    args = ["transfer", "--key", key, "--out", arrival]

    def step(action, *options):
        r = src.query(
            *args, action, transfer, "--sha256", fingerprint, *options, archive
        )
        assert (
            r["transfer_id"] == transfer and r["total_bytes"] == archive.stat().st_size
        )
        return r

    first = step("--begin", "--max-chunks", "1")
    assert (
        first["phase"] == "paused"
        and first["verified_chunks"] == 1
        and not arrival.exists()
    )
    assert "does not match" in src.call(
        *args, "--resume", transfer, "--inspect", archive, denied=True
    )
    inspected = step("--resume", "--inspect")
    assert (
        inspected["reused_bytes"] == first["verified_bytes"]
        and inspected["copied_bytes"] == 0
    )
    second = step("--resume", "--max-chunks", "2")
    assert (
        second["phase"] == "paused"
        and second["verified_chunks"] == 3
        and not arrival.exists()
    )
    done = step("--resume")
    assert (
        done["phase"] == "complete"
        and done["missing_bytes"] == 0
        and done["reused_chunks"] == 3
    )
    assert dst.query("verify", "--key", key, "--sha256", fingerprint, arrival)[
        "projects"
    ] == [name]
    fork = ["fork", "arrival", "--key", key, "--sha256", fingerprint, arrival]
    proposal = dst.query(*fork, "-n")
    assert (
        proposal["fork"]["source"] == name
        and proposal["fork"]["archive_sha256"] == fingerprint
    )
    new = dst.call(*fork, "--confirm", proposal["plan_id"])
    copy = dst.query("status", "--id", "arrival", "--json")
    assert (
        new == copy["id"]
        and new != name
        and copy["binding"] is None
        and copy["network"] == "off"
    )
    assert (
        batch(
            dst,
            "arrival",
            'test "$(cat proof.txt)" = seed-63; echo changed > proof.txt; sha256sum weight',
        )
        == initial
    )
    assert (
        batch(src, "proof", 'test "$(cat proof.txt)" = seed-63; sha256sum weight')
        == initial
    )
    assert src.query("status", "--id", "proof", "--json")["phase"] == "stopped"
    keys = (
        "phase",
        "verified_bytes",
        "total_bytes",
        "copied_chunks",
        "reused_chunks",
        "missing_chunks",
    )
    return dict(
        binary=PIN,
        mode=spec["mode"],
        lifecycle=spec["lifecycle"],
        detach=phase,
        reattached_pid=pid,
        verified_points=checkpoints,
        progress=[{k: r[k] for k in keys} for r in [first, inspected, second, done]],
        changed_identity=True,
        payload_bytes=3200000,
        source_preserved=True,
    )


if __name__ == "__main__":
    if not __debug__ or os.getuid() == 0:
        raise SystemExit("unprivileged lab with assertions required")
    os.umask(0o077)
    out = Path(sys.argv[1]).resolve()
    out.mkdir()
    result = run(out, Path(sys.argv[2]).resolve())
    (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")
