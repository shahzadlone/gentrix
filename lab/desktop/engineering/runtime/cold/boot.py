"""Host only. Two KVM processes; their sole shared writable medium is state.img."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from select import select
import signal
import subprocess as sp
import sys
from time import monotonic, sleep
from uuid import UUID, uuid4

Q = Path(os.environ["Q"])
QEMU = Q / "bin/qemu-system-x86_64"
ENV = {"PATH": "/usr/bin", "LD_LIBRARY_PATH": str(Q / "lib")}
SPACES = ("alpha", "beta", "gamma")


class Serial:
    def __init__(self, vm):
        self.vm = vm
        self.buf = b""

    def receive(self):
        deadline = monotonic() + 25
        while True:
            while b"\n" not in self.buf:
                if not select([self.vm.stdout], [], [], max(0, deadline - monotonic()))[
                    0
                ]:
                    raise TimeoutError(self.buf[-300:])
                chunk = os.read(self.vm.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError("guest exited")
                self.buf += chunk
            line, self.buf = self.buf.split(b"\n", 1)
            if line.startswith(b"GX:"):
                if line == b"GX:failed":
                    raise RuntimeError("guest failed")
                return line[3:].decode()
            if line.strip():
                print(line.decode(errors="replace"), file=sys.stderr)

    def exchange(self, message):
        self.vm.stdin.write((message + "\n").encode())
        self.vm.stdin.flush()
        return self.receive()

    def ask(self, op="state", epoch=None, *, space="beta", expect="ok", **args):
        if op != "state":
            args["epoch"] = epoch
        reply = json.loads(self.exchange(json.dumps(dict(op=op, space=space, **args))))
        assert reply["result"] == expect and reply["space"] == space, (op, reply)
        return reply

    def line(self, epoch, tab, pane, text, marker):
        # A key acknowledgement alone does not establish execution. The marker
        # includes Bash's own PID, so echoing the command line cannot satisfy it.
        state = self.ask("run", epoch, tab=tab, pane=pane, text=text)
        deadline = monotonic() + 4
        while True:
            assert state["epoch"] == epoch
            screen = panes(state)[pane]
            expected = marker.format(pid=screen["shell"])
            if expected in screen["text"].splitlines():
                return expected
            if monotonic() >= deadline:
                raise TimeoutError((expected, screen))
            sleep(0.01)
            state = self.ask()


@contextmanager
def boot(mode):
    start = monotonic()
    with sp.Popen(
        [
            QEMU,
            "-L",
            Q / "share/qemu",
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
            "1024",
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
            "console=ttyS0,115200 quiet panic=1 init=/init",
            "-drive",
            "file=state.img,if=virtio,format=raw,cache=none",
        ],
        env=ENV,
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
    ) as vm:
        try:
            guest = Serial(vm)
            tag, guest.kernel, guest.boot_id = guest.receive().split()
            assert tag == "boot" and UUID(guest.boot_id).int
            assert guest.exchange(mode) == "ready"
            guest.ready_ms = round(1000 * (monotonic() - start), 1)
            yield guest
        finally:
            vm.kill()
            vm.wait()
        assert vm.returncode == -signal.SIGKILL


def panes(state):
    return {p["id"]: p for t in state["tabs"] for p in t["panes"]}


def snapshot(guest, state, inventory, ptys, notes):
    tabs = [
        dict(
            id=t["id"],
            title=t["title"],
            parked=t["parked"],
            panes=[p["id"] for p in t["panes"]],
        )
        for t in state["tabs"]
    ]
    assert state["active"] == 2 and state["epoch"]
    assert [(t["id"], t["parked"], t["panes"]) for t in tabs] == [
        (1, True, [0, 1]),
        (2, False, [2, 3]),
    ]
    assert inventory["ptys"] == len(inventory["shells"]) == ptys
    assert bool(inventory["owners"]) == bool(ptys)
    if ptys:
        assert state["phase"] == "ready"
        for tab in state["tabs"]:
            assert all(p["parked"] == tab["parked"] for p in tab["panes"])
        shells = [p["shell"] for p in panes(state).values()]
        assert len(set(shells)) == 4 and set(shells) <= set(inventory["shells"])
    else:
        assert state["phase"] == "offline"
        assert all(not p["shell"] and not p["text"] for p in panes(state).values())
        shells = []
    file = bytes(inventory["file"]).decode()
    assert file == "".join(line + "\n" for line in notes), file
    return dict(
        boot_id=guest.boot_id,
        epoch=state["epoch"],
        ptys=inventory["ptys"],
        layout=dict(active=state["active"], tabs=tabs),
        shells=shells,
        file=file.splitlines(),
    )


def exercise():
    with boot("init") as live:
        epochs = {s: live.ask(space=s)["epoch"] for s in SPACES}
        assert len(set(epochs.values())) == 3
        old = epochs["beta"]
        notes = [f"{live.boot_id[:8]}-{i}" for i in range(4)]
        markers = []
        for tab in (1, 2):
            if tab == 2:
                live.ask("new", old, allocation=uuid4().hex)
            live.ask("split", old, tab=tab, allocation=uuid4().hex)
            for i in (tab * 2 - 2, tab * 2 - 1):
                line = f'cold={notes[i]}; echo "$cold" >> /state/beta/notes.txt; echo OLD-$$-$cold'
                markers.append(live.line(old, tab, i, line, "OLD-{pid}-" + notes[i]))
        # Flush the user file, not the next catalog change. Cut the whole VM on
        # the park reply without another guest call, stop, unmount or disk sync.
        assert live.exchange("!sync") == "synced"
        inventory = json.loads(live.exchange("!inventory"))
        parked = live.ask("park", old, tab=1)
    before = snapshot(live, parked, inventory, 6, notes)
    before.update(ready_ms=live.ready_ms, markers=markers)
    assert before["epoch"] == old

    with boot("serve") as cold:
        assert cold.kernel == live.kernel and cold.boot_id != live.boot_id
        states = {s: cold.ask(space=s, expect="offline") for s in SPACES}
        for s, state in states.items():
            assert state["phase"] == "offline" and state["epoch"] == epochs[s]
        attempt = dict(tab=2, pane=2, text="echo BAD >> /state/beta/notes.txt")
        refused = cold.ask("run", old, expect="offline", **attempt)
        wrong = cold.ask("restart", epochs["alpha"], expect="stale")
        offline = snapshot(
            cold, states["beta"], json.loads(cold.exchange("!inventory")), 0, notes
        )
        offline.update(
            ready_ms=cold.ready_ms,
            run=refused["result"],
            wrong_epoch=wrong["result"],
            spaces={s: state["phase"] for s, state in states.items()},
        )
        assert offline["layout"] == before["layout"]

        restarted = cold.ask("restart", old)
        fresh = restarted["epoch"]
        assert fresh not in epochs.values()
        stale = cold.ask("run", old, expect="stale", **attempt)
        # A kernel may reuse numeric PIDs. Check the new epoch, actual shell
        # variables and append counts, with an execution barrier on every PTY.
        markers = []
        for tab in (2, 1):
            if tab == 1:
                cold.ask("recover", fresh, tab=1)
            for i in (tab * 2 - 2, tab * 2 - 1):
                markers.append(
                    cold.line(
                        fresh, tab, i, "echo NEW-$$-${cold-unset}", "NEW-{pid}-unset"
                    )
                )
        restart = snapshot(
            cold, restarted, json.loads(cold.exchange("!inventory")), 4, notes
        )
        restart.update(markers=markers, stale_run=stale["result"])
        assert restart["layout"] == before["layout"]
    return dict(
        kernel=live.kernel,
        cut="QEMU SIGKILL on park reply; guest sync before park",
        before=before,
        offline=offline,
        restart=restart,
    )


def main(out):
    with open("state.img", "xb") as disk:
        disk.truncate(512 * 1024 * 1024)
    sp.run(["mke2fs", "-q", "-F", "-t", "ext4", "state.img"], check=True)
    qemu = sp.check_output([QEMU, "--version"], env=ENV, text=True).splitlines()[0]
    result = dict(qemu=qemu, **exercise())
    (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
