"""Exercise actual Rust processes on anonymous fixture data in isolated runtime directories."""

import argparse
import ctypes
import json
import os
import platform
import pty
import select
import socket
import subprocess as sp
import tempfile
import termios
import time
from contextlib import ExitStack
from math import ceil
from pathlib import Path
from shutil import which
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
NOW = time.perf_counter_ns


def elapsed(start):
    return round((NOW() - start) / 1e6, 3)


def summary(points):
    ordered = sorted(points)
    return {f"p{p}": ordered[ceil(len(points) * p / 100) - 1] for p in (50, 95, 99, 100)}


def until(fn, description):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if result := fn():
            return result
        time.sleep(0.002)
    raise TimeoutError(description)


def screen(msg):
    f = msg.split()
    assert f[0] == "screen" and len(f) == 20, msg[:120]
    names = "revision offset writer size shell status drained fg cols rows x y alt history responses overflow evicted"
    values = {k: int(v) if k != "status" else v for k, v in zip(names.split(), f[2:19], strict=True)}
    assert not values["overflow"]
    return SimpleNamespace(epoch=f[1], text=bytes.fromhex(f[19]).decode(), **values)


class Stream:
    def __init__(self, rig, pane=0, observer=False):
        self.sock = rig.stack.enter_context(socket.socket(socket.AF_UNIX))
        self.sock.settimeout(5)
        self.sock.connect(str(rig.root / ("view" if observer else "control")))
        self.rx = rig.stack.enter_context(self.sock.makefile("rb"))
        self.first = screen(self.ask(f"join-v1 {pane} {rig.epoch}"))
        self.grants = {}
        self.seq = 0

    def ask(self, request):
        self.sock.sendall((request + "\n").encode())
        line = self.rx.readline()
        assert line.endswith(b"\n"), (request[:60], "lost stream")
        return line.decode().strip()

    def get(self):
        return screen(self.ask("get"))

    def expect(self, text, check=lambda s: True):
        def matches():
            self.last = self.get()
            return self.last if text.rstrip(" ") in self.last.text and check(self.last) else None

        try:
            return until(matches, text)
        except TimeoutError:
            print(self.last.text.strip()[-450:], self.last.status, self.last.alt, flush=True)
            raise

    def grant(self, kind="writer"):
        answer = self.ask(f"{kind} {getattr(self.get(), kind)}").split()
        assert answer[0] == "granted", answer
        self.grants[kind] = int(answer[1])
        if kind == "writer":
            self.seq = 0
        return self.grants[kind]

    def key(self, data):
        data = data.encode() if isinstance(data, str) else data
        self.seq += 1
        answer = self.ask(f"key {self.grants['writer']} {self.seq} {data.hex()}")
        assert answer == f"written {len(data)}", answer

    def close(self):
        self.rx.close()
        self.sock.close()


def terminate(p):
    if p.poll() is None:
        p.kill()
    p.wait(timeout=3)


class Rig:
    def spawn(self, *args):
        p = self.stack.enter_context(
            sp.Popen([BIN, *args], cwd=self.root, env={}, stdin=sp.PIPE, stdout=sp.PIPE)
        )
        self.stack.callback(terminate, p)
        return p

    def __init__(self, stack, mode, n=1):
        self.stack = stack
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.home = self.root / "home"
        (self.home / "bin").mkdir(parents=True)
        (self.home / "bin/tmux").symlink_to(which("tmux"))
        (self.home / "child.py").symlink_to(HERE / "child.py")
        self.start = NOW()
        self.owner = self.spawn(mode, str(n))
        ready, self.epoch, count = self.owner.stdout.readline().decode().split()
        assert ready == "ready" and int(count) == n
        if mode == "keeper":
            self.replace()

    def replace(self):
        self.node = self.spawn("node", self.epoch)
        assert self.node.stdout.readline().decode().split()[:2] == ["ready", self.epoch]

    def note(self, name):
        (self.home / name).touch()

    def log(self):
        path = self.home / "witness"
        return path.read_text().splitlines() if path.exists() else []

    def recorded(self, name):
        until(lambda: name in self.log(), name)

    def run(self, *args, keys=b""):
        return sp.run(
            [BIN, *args], check=False, cwd=self.root, env={}, capture_output=True, input=keys, timeout=4
        )


def memory(pids):
    totals = {"pss_kib": 0, "private_dirty_kib": 0, "fds": 0}
    for pid in pids:
        path = Path("/proc") / str(pid)
        data = (path / "smaps_rollup").read_text().splitlines()
        fields = {
            line.split(":")[0]: int(line.split()[1])
            for line in data[1:]
            if ":" in line and line.split()[1].isdigit()
        }
        totals["pss_kib"] += fields["Pss"]
        totals["private_dirty_kib"] += fields["Private_Dirty"]
        totals["fds"] += len(list((path / "fd").iterdir()))
    return totals


def lifecycle(mode):
    with ExitStack() as stack:
        r = Rig(stack, mode)
        watch = Stream(r, observer=True)
        shell = watch.expect("lab $ ")
        assert shell.fg == shell.shell
        proof = {"initial_prompt_ms": elapsed(r.start)}
        observed = r.spawn("observe", "0", r.epoch)
        typed = r.spawn("attach", "0", r.epoch)
        watch.expect("lab $ ", lambda s: s.writer == 1)
        draft = b"printf OK > receipt"
        typed.stdin.write(draft + b"\x1b[D")
        typed.stdin.flush()
        before = watch.expect(draft.decode(), lambda s: s.x == 6 + len(draft) - 1)
        terminate(typed)
        watch.expect(draft.decode(), lambda s: s.writer == 2)
        if mode == "keeper":
            terminate(r.node)
            watch.expect(draft.decode(), lambda s: s.writer > 2)
            r.replace()
        after = watch.get()
        assert (before.shell, before.text, before.x, before.y, before.offset) == (
            after.shell,
            after.text,
            after.x,
            after.y,
            after.offset,
        )
        assert not (r.home / "receipt").exists()
        assert draft in r.run("peek", "0", r.epoch).stdout
        observed.stdin.write(b"\x1d")
        observed.stdin.flush()
        assert observed.wait(timeout=3) == 0 and draft in observed.stdout.read()
        proof["draft"] = {
            "cursor": [after.x, after.y],
            "extra_output_bytes": after.offset - before.offset,
            "submitted": False,
            "independent_observer": True,
        }
        a, b = Stream(r), Stream(r)
        assert (
            watch.ask("writer 0")
            == watch.ask("size 0")
            == watch.ask("resize 0 20 5")
            == watch.ask("key 0 1 0d")
            == "observer"
        )
        old = a.grant()
        sg = a.grant("size")
        b.grant()
        assert a.ask(f"key {old} 1 0d") == b.ask(f"writer {old}") == "stale"
        assert b.ask(f"resize {sg} 30 10") == "stale"
        assert a.ask(f"resize {sg} 99 31") == "resized"
        b.grant("size")
        assert a.ask(f"resize {sg} 35 8") == "stale"
        assert not (r.home / "receipt").exists()
        b.key("\r")
        assert b.ask(f"key {b.grants['writer']} 1 0d") == "out-of-order"
        until(
            lambda: (r.home / "receipt").exists() and (r.home / "receipt").read_text() == "OK",
            "explicit submit",
        )
        b.key("stty size\r")
        s = watch.expect("31 99", lambda s: s.fg == s.shell)
        assert (s.cols, s.rows) == (99, 31)
        proof["permissions"] = {
            "observer_denials": 4,
            "stale_denials": 4,
            "duplicate": "out-of-order",
            "kernel_size": [s.cols, s.rows],
            "receipt": "OK",
        }
        b.key("python3 child.py background &\r")
        b.expect("[1] ", lambda s: s.fg == s.shell)
        for peer in (a, b, watch):
            peer.close()
        r.note("produce")
        r.recorded("background")
        watch = Stream(r, observer=True)
        assert watch.expect("PARKED-OUTPUT").shell == shell.shell
        a = Stream(r)
        a.grant()
        a.key("python3 child.py blocked\r")
        watch.expect("READER-PAUSED")
        accepted = 0
        for i in range(2, 50):
            answer = a.ask(f"key {a.grants['writer']} {i} " + "6b" * 1024)
            if answer == "busy":
                break
            accepted += int(answer.split()[1])
            if answer.startswith("partial"):
                break
        assert answer.startswith(("busy", "partial")), answer
        a.close()
        assert watch.get().fg != shell.shell
        r.note("resume")
        r.recorded(f"read {accepted}")
        watch.expect("READER-DONE", lambda s: s.fg == s.shell)
        proof["writer_pressure"] = {
            "response": answer,
            "accepted_bytes": accepted,
            "read_by_child": accepted,
        }
        a = Stream(r)
        a.grant()
        a.key("exec python3 child.py witness\r")
        r.recorded("pending")
        live = watch.expect("FOREGROUND")
        identity = next(line for line in reversed(r.log()) if line.startswith("start "))
        assert list(map(int, identity.split()[1:])) == [live.fg] * 3
        assert live.fg == live.shell == shell.shell
        slow = Stream(r, observer=True)
        screen(slow.ask("watch"))
        if mode == "keeper":
            terminate(r.node)
            until(lambda: a.ask("writer 0") == "revoked", "node authority revoked")
        else:
            a.close()
        r.note("continue")
        r.recorded("tail")
        drained = watch.expect("OUTPUT-END", lambda s: s.evicted > 0)
        replies = [item for item in r.log() if item.startswith("response ")]
        assert replies == ["response 1b5b313b313152"], replies
        assert drained.responses - live.responses == 7 and drained.fg == live.fg
        assert drained.offset - live.offset == 1048576 + len(b"nOUTPUT-END\r\n")
        if mode == "keeper":
            r.replace()
            assert a.ask("writer 0") == "revoked"
        fresh = Stream(r)
        assert fresh.first.shell == live.shell and fresh.first.text == drained.text
        tag, start, end, tail = fresh.ask("tail 0").split()
        assert (
            tag == "gap"
            and int(end) - int(start) == 65536
            and bytes.fromhex(tail).endswith(b"OUTPUT-END\r\n")
        )
        r.note("finish")
        final = watch.expect("FINAL-EXIT", lambda s: s.status == "exit:23" and s.drained)
        assert r.log().count("complete") == 1
        assert sum(line.startswith("start ") for line in r.log()) == 2
        proof["child_transcript"] = [
            "foreground started" if line.startswith("start ") else line for line in r.log()
        ]
        proof["output"] = {
            "bytes": drained.offset - live.offset,
            "evictions": drained.evicted,
            "reply": "ESC [ 1 ; 11 R",
            "responses": len(replies),
            "retained": int(end) - int(start),
            "gap": int(start),
            "status": final.status,
            "drained": bool(final.drained),
            "same_foreground": True,
            "background": True,
            "history_rows": drained.history,
        }
        return proof


def loss(mode):
    with ExitStack() as stack:
        r = Rig(stack, mode)
        a = Stream(r)
        a.expect("lab $ ")
        a.grant()
        a.key("python3 child.py loss\r")
        live = a.expect("LOSS-READY")
        witness = r.log()[0].split()
        assert list(map(int, witness[1:])) == [live.fg] * 3 and live.shell != live.fg
        observer = r.spawn("observe", "0", r.epoch)
        # read1 may stop at the first newline of the ANSI repaint.
        repaint = b""
        while b"LOSS-READY" not in repaint:
            part = observer.stdout.read1(8192)
            assert part
            repaint += part
        a.close()
        if mode == "keeper":
            terminate(r.node)
            r.note("continue")
            r.recorded("running")
            r.replace()
            again = Stream(r).expect("LOSS-OUTPUT")
            assert again.shell == live.shell and again.fg == live.fg
        else:
            r.note("continue")
            r.recorded("running")
        terminate(r.owner)
        if mode == "keeper":
            assert r.node.wait(timeout=3) != 0
        assert observer.wait(timeout=3) != 0
        r.recorded("hup")
        missing = r.run("peek", "0", r.epoch)
        assert missing.returncode != 0 and b"unknown" in missing.stderr
        if mode == "keeper":
            assert r.run("node", r.epoch).returncode != 0
        replacement = r.spawn(mode, "1")
        old = r.epoch
        r.epoch = replacement.stdout.readline().decode().split()[1]
        assert old != r.epoch
        if mode == "keeper":
            r.replace()
        assert b"wrong-owner" in r.run("peek", "0", old).stderr
        assert "LOSS-READY" not in Stream(r).expect("lab $ ").text
        assert r.log().count("hup") == 1 and len(r.log()) == 3
        return {
            "node_replacement_preserves_job": mode == "keeper",
            "owner_loss": "unknown",
            "witness": "SIGHUP",
            "old_epoch": "wrong-owner",
            "starts": 1,
        }


def terminal(mode):
    with ExitStack() as stack:
        r = Rig(stack, mode)
        observer = Stream(r, observer=True)
        shell = observer.expect("lab $")
        master, slave = pty.openpty()
        stack.callback(os.close, master)
        stack.callback(os.close, slave)
        termios.tcsetwinsize(slave, (40, 120))
        original = termios.tcgetattr(slave)
        client = stack.enter_context(
            sp.Popen([BIN, "attach", "0", r.epoch], cwd=r.root, env={}, stdin=slave, stdout=slave)
        )
        stack.callback(terminate, client)
        observer.expect("lab $", lambda s: s.writer == 1)
        assert not termios.tcgetattr(slave)[3] & termios.ICANON
        os.write(master, b"echo $((33*13))\r")
        output = bytearray()
        deadline = time.monotonic() + 4
        while b"\r\n429\r\nlab $" not in output:
            assert select.select([master], [], [], max(0, deadline - time.monotonic()))[0]
            output.extend(os.read(master, 8192))
        os.write(master, b"\x1d")
        assert client.wait(timeout=3) == 0
        assert termios.tcgetattr(slave) == original
        final = observer.expect("\n429\nlab $", lambda s: s.writer == 2)
        assert final.shell == shell.shell and final.fg == shell.shell
        return {"tty_raw": True, "arithmetic": 429, "detached": True, "termios_restored": True}


def exit_order(mode):
    observations = {}
    for case, marker, interim, code in [
        ("exit-first", "holding", ("exit:31", 0), 31),
        ("drain-first", "closed", ("pending", 1), 32),
    ]:
        with ExitStack() as stack:
            r = Rig(stack, mode)
            writer = Stream(r)
            writer.expect("lab $")
            writer.grant()
            observer = Stream(r, observer=True)
            screen(observer.ask("watch"))
            writer.key(f"exec python3 child.py {case}\r")
            r.recorded(marker)
            # Require a push. Neither polling nor a new request may wake the owner.
            while True:
                event = screen(observer.rx.readline().decode())
                if (event.status, event.drained) == interim:
                    break
            r.note("release")
            last = writer.expect(
                "LATE-OUTPUT" if code == 31 else "",
                lambda s, expected=f"exit:{code}": s.drained and s.status == expected,
            )
            observations[case] = [list(interim), [last.status, last.drained]]
    return observations


def workloads(mode):
    with ExitStack() as stack:
        r = Rig(stack, mode)
        a = Stream(r)
        shell = a.expect("lab $ ").shell
        a.grant()
        a.key("vim -Nu NONE -n -i NONE note\r")
        first = a.expect("[New]", lambda s: s.alt and s.fg != shell)
        a.key("iVIM-MARK")
        a.expect("VIM-MARK")
        a.close()
        if mode == "keeper":
            terminate(r.node)
            r.replace()
        a = Stream(r)
        assert a.first.fg == first.fg and a.first.alt and "VIM-MARK" in a.first.text
        a.grant()
        a.key("-SAVED\x1b:wq\r")
        a.expect("lab $ ", lambda s: s.fg == shell and not s.alt)
        assert (r.home / "note").read_text() == "VIM-MARK-SAVED\n"
        a.key("seq 1 400 | less\r")
        a.expect("\n37\n", lambda s: s.alt and s.fg != shell)
        a.key("G")
        a.expect("\n400\n")
        a.key("q")
        a.expect("lab $ ", lambda s: s.fg == shell and not s.alt)
        a.key("PYTHON_BASIC_REPL=1 python3 -I -q\r")
        a.expect(">>> ")
        a.key("19*23\r")
        a.expect("\n437\n")
        a.key("exit()\r")
        a.expect("lab $ ", lambda s: s.fg == shell)
        a.key(
            "tmux -L fixture -f /dev/null new-session 'printf NESTED; read value; echo $value > nested'\r"
        )
        a.expect("NESTED", lambda s: s.alt and s.fg != shell)
        a.key("inner\r")
        a.expect("lab $ ", lambda s: s.fg == shell and not s.alt)
        assert (r.home / "nested").read_text() == "inner\n"
        a.key("kill -KILL $$\r")
        a.expect("", lambda s: s.status == "signal:9" and s.drained)
        return {
            "vim": "VIM-MARK-SAVED",
            "less": "line 400",
            "python": 437,
            "tmux": "inner",
            "shell": "signal:9",
        }


def pressure(mode):
    with ExitStack() as stack:
        r = Rig(stack, mode, 30)
        clients = [Stream(r, i) for i in range(30)]
        for c in clients:
            c.expect("lab $ ")
            c.grant()
        editor = clients[0]
        editor.key("vim -Nu NONE -n -i NONE edit\r")
        editor.expect("[New]", lambda s: s.alt)
        editor.key("i")
        editor.expect("-- INSERT --")
        text = ""

        def measure():
            nonlocal text
            samples = []
            for i in range(100):
                key = chr(97 + i % 26)
                text += key
                start = NOW()
                editor.key(key)
                while not editor.get().text.startswith(text):
                    if elapsed(start) > 2500:
                        raise TimeoutError("Vim input")
                samples.append(elapsed(start))
            return {"ms": samples, **summary(samples)}

        quiet = measure()
        editor.key("\x15")
        until(lambda: not editor.get().text.startswith(text), "clear line")
        text = ""
        for c in clients[1:]:
            c.key("python3 child.py noise\r")
        for c in clients[1:]:
            c.expect("NOISE-READY")
        r.note("start")
        for c in clients[1:]:
            c.expect("pane output")
        before = [c.get().offset for c in clients[1:]]
        stalled = Stream(r, 1, True)
        screen(stalled.ask("watch"))
        start = NOW()
        noisy = measure()
        duration = elapsed(start)
        after = [c.get().offset for c in clients[1:]]
        until(lambda: editor.get().evicted > 0, "slow watcher")
        r.note("stop")
        delta = [b - a for a, b in zip(before, after, strict=True)]
        assert min(delta) > 0
        for c in clients[1:]:
            c.expect("NOISE-DONE")
        editor.key("\x1b:wq\r")
        editor.expect("lab $ ", lambda s: s.fg == s.shell)
        assert (r.home / "edit").read_text() == text + "\n"
        return {
            "quiet": quiet,
            "noisy": noisy,
            "producer_bytes": delta,
            "editor_ms": duration,
            "evictions": editor.get().evicted,
        }


def idle(mode, n):
    with ExitStack() as stack:
        r = Rig(stack, mode, n)
        services = [r.owner.pid] + ([r.node.pid] if mode == "keeper" else [])
        sessions = [Stream(r, i, True) for i in range(n)]
        pids = [c.expect("lab $ ").shell for c in sessions]
        assert len(set(pids)) == n
        for c in sessions:
            c.close()
        first = Stream(r, observer=True)
        data = {"one_view": memory(services), "shells": memory(pids)}
        others = [Stream(r, observer=True) for _ in range(3)]
        data["four_views"] = memory(services)
        for c in others:
            c.close()
        if n == 1:
            writer = Stream(r)
            writer.grant()
            writer.key("seq 1 10060\r")
            writer.close()
            state = first.expect("10060\nlab $", lambda s: s.history > 9000 and s.writer == 2)
            data["history_rows"] = state.history
            expected = state.text.rstrip("\n").replace("\n", "\r\n").encode()
            data["before"] = memory(services)
            samples = []
            for _ in range(100):
                start = NOW()
                # The Rust client enables stdin only after its explicit writer grant.
                result = r.run("attach", "0", r.epoch, keys=b"\x1d")
                samples.append(elapsed(start))
                assert result.returncode == 0 and expected in result.stdout, result.stderr
            final = first.expect("10060\nlab $", lambda s: s.writer == 202)
            assert final.offset == state.offset and final.shell == state.shell
            data["after"] = memory(services)
            data["attach"] = {"ms": samples, **summary(samples)}
        return data


def run(mode):
    results = {}
    for check in (lifecycle, loss, terminal, exit_order, workloads, pressure):
        print(mode, check.__name__, flush=True)
        results[check.__name__] = check(mode)
    results["idle"] = {str(n): idle(mode, n) for n in [1, 10, 100]}
    cold = []
    for _ in range(20):
        with ExitStack() as stack:
            rig = Rig(stack, mode)
            stream = Stream(rig)
            stream.expect("lab $")
            stream.grant()
            stream.key("echo $((11*37))\r")
            stream.expect("\n407\nlab $")
            cold.append(elapsed(rig.start))
    results["new_owner"] = {"ms": cold, **summary(cold)}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    BIN = args.binary.resolve(strict=True)
    assert which("tmux") and which("less") and which("vim")
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
    manifest = {
        "linux": platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
    }
    for cmd in ("rustc -V", "bash --version", "vim --version", "less --version", "tmux -V"):
        manifest[cmd.split()[0]] = sp.check_output(cmd.split(), text=True).splitlines()[0]
    env = dict(
        os.environ, PKG_CONFIG_PATH=str(Path(os.environ.get("GHOSTTY_PREFIX", "/usr")) / "lib/pkgconfig")
    )
    manifest["ghostty"] = sp.check_output(
        ["pkg-config", "--modversion", "libghostty-vt"], text=True, env=env
    ).strip()
    output = {"build": manifest}
    for mode in ["keeper", "single"]:
        output[mode] = run(mode)
        try:
            while os.waitpid(-1, 0)[0]:
                pass
        except ChildProcessError:
            pass
    args.destination.write_text(json.dumps(output, indent=2) + "\n")
