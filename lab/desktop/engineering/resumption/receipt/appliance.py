"""No network cards, host shares, inherited PTYs or saved guest RAM."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from select import select
import subprocess as sp
from time import monotonic

TARGET = "home/ridgeline/review#1"


class Recipient:
    def __init__(self, root, mode):
        self.mode = mode
        self.disk = root / (mode + ".img")
        with self.disk.open("xb") as f:
            f.truncate(192 * 1024 * 1024)
        sp.run(["mke2fs", "-q", "-F", "-t", "ext4", self.disk], check=True)
        self.boots = []
        self.vm = None

    def stop(self):
        if self.vm:
            self.vm.kill()
            self.vm.wait()
            self.vm.stdin.close()
            self.vm.stdout.close()
            self.vm = None

    def line(self):
        end = monotonic() + 18
        while True:
            while b"\n" not in self.buf:
                if not select([self.vm.stdout], [], [], max(0, end - monotonic()))[0]:
                    raise TimeoutError(self.buf[-300:])
                chunk = os.read(self.vm.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError("VM exited")
                self.buf += chunk
            line, self.buf = self.buf.split(b"\n", 1)
            if line.startswith(b"GX:"):
                if line.strip() == b"GX:STOP":
                    raise RuntimeError("receiver failed")
                return line.strip()[3:].decode()
            if line.strip():
                print(line[:200], flush=True)

    def start(self):
        assert self.vm is None
        start = monotonic()
        q = Path(os.environ["Q"])
        kernel = os.getenv(
            "GUEST_KERNEL", f"/usr/lib/modules/{os.uname().release}/vmlinuz"
        )
        self.vm = sp.Popen(
            [
                q / "bin/qemu-system-x86_64",
                "-L",
                q / "share/qemu",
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
                kernel,
                "-initrd",
                Path(os.environ["IMAGE"]) / "boot.cpio",
                "-append",
                "console=ttyS0,115200 quiet panic=1 init=/init",
                "-drive",
                f"file={self.disk},if=virtio,format=raw,cache=none",
            ],
            env={"PATH": "/usr/bin", "LD_LIBRARY_PATH": str(q / "lib")},
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
        )
        self.buf = b""
        assert self.line() == "boot"
        self.sendline(self.mode)
        assert self.line() == "ready"
        self.boots.append(round(1000 * (monotonic() - start), 1))

    def sendline(self, text):
        self.vm.stdin.write((text + "\n").encode())
        self.vm.stdin.flush()

    def ask(self, op, device="phone", target=TARGET, **values):
        self.sendline(json.dumps(dict(op=op, device=device, target=target, **values)))
        answer = self.line()
        if answer == "cut":
            self.stop()
            return {"result": "interrupted"}
        return json.loads(answer)

    def grant(self, device="phone", **opts):
        assert self.ask("offer", device, **opts) == {"result": "offered"}
        r = self.ask("status", device)
        assert r.pop("result") == "ready"
        return r


@contextmanager
def appliance(root, mode):
    owner = Recipient(root, mode)
    try:
        owner.start()
        yield owner
    finally:
        owner.stop()
