"""A different pair of Linux kernels for each phase of a disconnected replication test."""

import json
import os
import socket
import subprocess as sp
from contextlib import ExitStack
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
from time import monotonic


def power_off(proc):
    proc.kill()
    proc.wait()


def reboot(step):
    start = monotonic()
    active = {}
    records = [[], []]
    pending = [b"", b""]
    connected = step in ("exchange", "resolve")
    with ExitStack() as stack, DefaultSelector() as mux:
        if connected:
            cable = [stack.enter_context(x) for x in socket.socketpair()]
        for i in (0, 1):
            node = i + 1
            args = [
                "qemu-system-x86_64",
                "-nodefaults",
                "-no-user-config",
                "-no-reboot",
                "-display",
                "none",
                "-serial",
                "stdio",
                "-m",
                "896",
                "-smp",
                "2",
                "-machine",
                "pc,accel=kvm",
                "-cpu",
                "host",
                "-kernel",
                os.environ["GUEST_KERNEL"],
                "-initrd",
                "boot.cpio",
                "-append",
                f"console=ttyS0 panic=1 quiet init=/init step={step} node={node}",
                "-drive",
                f"file=node{node}.img,if=virtio,format=raw,cache=none",
            ]
            if "QEMU_FIRMWARE" in os.environ:
                args += ["-L", os.environ["QEMU_FIRMWARE"]]
            fds = []
            if connected:
                fd = cable[i].fileno()
                fds.append(fd)
                args += [
                    "-netdev",
                    f"socket,id=wire,fd={fd}",
                    "-device",
                    f"virtio-net-pci,netdev=wire,mac=52:54:00:00:00:0{node}",
                ]
            else:
                args += ["-nic", "none"]
            log = stack.enter_context(open(f"{step}-{node}.log", "wb"))
            proc = stack.enter_context(
                sp.Popen(
                    args,
                    pass_fds=fds,
                    stdout=sp.PIPE,
                    stdin=sp.DEVNULL,
                    stderr=sp.STDOUT,
                )
            )
            stack.callback(power_off, proc)
            active[i] = log
            mux.register(proc.stdout, EVENT_READ, i)
        if connected:
            for end in cable:
                end.close()
        while active:
            ready = mux.select(max(0, 65 - (monotonic() - start)))
            if not ready:
                raise TimeoutError(step)
            for key, _ in ready:
                i = key.data
                chunk = os.read(key.fd, 65536)
                active[i].write(chunk)
                if not chunk:
                    raise RuntimeError((step, i + 1))
                pending[i] += chunk
                while b"\n" in pending[i]:
                    line, pending[i] = pending[i].split(b"\n", 1)
                    line = line.strip()
                    if not line.startswith(b"GX:"):
                        continue
                    if line == b"GX:FAILED":
                        raise RuntimeError((step, i + 1))
                    if line == b"GX:DONE":
                        mux.unregister(key.fd)
                        del active[i]
                        break
                    records[i].append(json.loads(line[3:]))
    for rows in records:
        assert [r["engine"] for r in rows] == (
            ["sqlite", "sqlite", "defra", "defra"] if connected else ["sqlite", "defra"]
        )
        assert len({r["hash"] for r in rows}) == 1
    if connected or step == "cold":
        assert records[0] == records[1]
    print(
        step,
        [r[0]["intents"] for r in records],
        [r[0]["conflicts"] for r in records],
        flush=True,
    )
    return {
        "connected": connected,
        "elapsed_ms": round(1000 * (monotonic() - start), 1),
        "nodes": records,
    }


if __name__ == "__main__":
    records = {
        step: reboot(step)
        for step in ("offline", "exchange", "decide", "resolve", "cold")
    }
    assert (
        records["resolve"]["nodes"][0][-1]["scalars"]
        == records["cold"]["nodes"][0][-1]["scalars"]
    )
    Path("results.json").write_text(json.dumps(records, separators=(",", ":")) + "\n")
