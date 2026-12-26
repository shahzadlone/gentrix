"""Abruptly stop a networkless guest with no host shares, reopen only its scratch disk."""

import json
import os
import subprocess as sp
import sys
from pathlib import Path
from select import select
from time import monotonic


def boot(tag, until):
    start = monotonic()
    args = [
        "qemu-system-x86_64",
        "-nodefaults",
        "-no-user-config",
        "-no-reboot",
        "-display",
        "none",
        "-serial",
        "stdio",
        "-nic",
        "none",
        "-m",
        "640",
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
        "console=ttyS0 panic=1 quiet init=/init",
        "-drive",
        "file=state.img,if=virtio,format=raw,cache=none",
    ]
    if "QEMU_FIRMWARE" in os.environ:
        args += ["-L", os.environ["QEMU_FIRMWARE"]]
    events = []
    views = []
    with (
        Path(tag + ".log").open("wb") as log,
        sp.Popen(args, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.STDOUT) as vm,
    ):
        pending = b""
        try:
            while True:
                if not select([vm.stdout], [], [], max(0, 35 - (monotonic() - start)))[
                    0
                ]:
                    raise TimeoutError(tag)
                chunk = os.read(vm.stdout.fileno(), 65536)
                log.write(chunk)
                if not chunk:
                    raise RuntimeError(tag)
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    line = line.strip()
                    if not line.startswith(b"GX:"):
                        continue
                    if line.startswith(b"GX:VIEW:"):
                        views.append(line[8:].decode())
                        continue
                    stage = line[3:].decode()
                    events.append([stage, round(1000 * (monotonic() - start), 2)])
                    print(tag, events[-1], flush=True)
                    if stage == "FAILED":
                        raise RuntimeError("guest assertion")
                    if stage == until:
                        return events, views
        finally:
            vm.kill()
            vm.wait()


def main(out):
    os.chdir(out)
    stores = json.loads(
        (Path(__file__).resolve().parents[1] / "catalog/results.json").read_text()
    )["restored_views"]
    assert stores["sqlite"] == stores["defra"]
    rows = []
    for k, v in stores["sqlite"].items():
        rows.append(
            (
                v["tab"]["number"],
                k,
                v["tab"]["split"],
                *[p["number"] for p in v["panes"]],
            )
        )
    assert len(rows) == 15
    Path("ram/seed.sql").write_text(
        "".join(f"INSERT INTO views VALUES {r};\n" for r in sorted(rows))
    )
    expected = ["|".join(map(str, r)) for r in sorted(rows)]
    Path("ram/expected").write_text("\n".join(expected) + "\n")
    paths = [str(f.relative_to("ram")) for f in sorted(Path("ram").rglob("*"))]
    with open("boot.cpio", "xb") as init:
        sp.run(
            ["cpio", "-o", "-H", "newc", "--owner=0:0"],
            input="\n".join(paths) + "\n",
            cwd="ram",
            text=True,
            stdout=init,
            check=True,
        )
    with open("state.img", "xb") as disk:
        disk.truncate(128 * 1024 * 1024)
    sp.run(["mke2fs", "-q", "-t", "ext4", "-F", "state.img"], check=True)
    cut, _ = boot("before", "CUT")
    cold, actual = boot("after", "SAFE")
    assert actual == expected
    assert [e[0] for e in cut] == ["JOBS", "COMMIT", "CUT"] and [
        e[0] for e in cold
    ] == ["RECONCILED", "SAFE"]
    info = {
        "before": cut,
        "after": cold,
        "views": actual,
        "qemu": sp.check_output(
            ["qemu-system-x86_64", "-version"], text=True
        ).splitlines()[0],
        "kernel": os.uname().release,
        "sqlite": sp.check_output(["sqlite3", "--version"], text=True).split()[0],
    }
    Path("results.json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
