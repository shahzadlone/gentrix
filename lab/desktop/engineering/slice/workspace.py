"""Trusted local lab adapters. One Rust owner and one signed journal per workspace."""

from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import subprocess as sp
import sys
from threading import Lock
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "resumption/receipt")]
from appliance import appliance
from ownership.receipt.controller import Controller
from ownership.terminal.session import Pane, trial


class Shell:
    def __init__(self, stack, stage, root):
        trial.BIN = stage / "owner-candidate"
        # Stop the pane before the most recently attached client is closed.
        self.rig = trial.Rig(stack.enter_context(ExitStack()), "keeper")
        self.pty = Pane(self.rig)
        stack.callback(self.close)
        self.parked = self.narrow = False
        self.copy = None
        self.metrics = {}
        self.pid = self.pty.client.expect("lab $").shell
        (self.rig.home / "ridgeline").symlink_to(root)
        self.pty.client.key("cd ~/ridgeline && dirs\r")
        self.pty.client.expect(
            "~/ridgeline",
            lambda f: (
                f.text.count("~/ridgeline") == 2 and f.text.rstrip().endswith("lab $")
            ),
        )
        assert (Path("/proc") / str(self.pid) / "cwd").resolve() == root
        assert self.pty.study("arm original") == "armed"

    def close(self):
        assert self.pty.client.ask("stop-v1 " + self.rig.epoch) == "stopped"
        assert self.rig.owner.wait(timeout=4) == self.rig.node.wait(timeout=4) == 0

    def refresh(self):
        frame = self.pty.client.get()
        assert (
            frame.shell == self.pid
            and frame.epoch == self.rig.epoch
            and not frame.drained
        )
        return frame.text.rstrip()

    def action(self, op, state):
        p = self.pty
        if op == "verify":
            p.client.key("sha256sum leaf.txt && cat leaf.txt && echo\r")
            p.client.expect(
                state["sha"] + "  leaf.txt", lambda f: state["word"] in f.text
            )
            self.metrics["terminal_sha"] = state["sha"]
        elif op == "history":
            self.copy = p.capture()
            saved = p.fetch(self.copy)
            self.metrics["copy"] = self.copy | dict(sha256=sha256(saved).hexdigest())
            p.resize(17, 40)
            self.narrow = True
        elif op == "live":
            p.resize(120, 40)
            self.narrow = False
        elif op == "park":
            self.old = p.client.grants["writer"]
            assert p.client.ask("park") == "parked"
            self.parked = True
        elif op == "resume":
            assert p.client.ask("resume") == "live"
            # The old grant must fail even before another writer joins.
            assert p.client.ask(f"key {self.old} {p.client.seq + 1} 78") == "stale"
            self.metrics["old_writer"] = "stale"
            p.attach()
            self.parked = False

    def reattach(self):
        before = self.pty.client.get()
        self.pty.replace_node()
        self.pty.attach()
        after = self.pty.client.get()
        assert (before.shell, before.text, before.offset) == (
            after.shell,
            after.text,
            after.offset,
        )
        assert (
            sha256(self.pty.fetch(self.copy)).hexdigest()
            == self.metrics["copy"]["sha256"]
        )
        self.metrics.update(
            offset=after.offset, same_grid=True, same_copy=True, shell=after.shell
        )


class Journal:
    def __init__(self, stack):
        root = Path.cwd() / "ledger"
        root.mkdir()
        self.vm = stack.enter_context(appliance(root, "ledger"))
        self.db = Controller(root, self.vm)
        # This key is the service, not the phone. TLS identity is checked at ingress.
        self.key = self.db.keys[0]
        self.db.allowed = [self.key]
        for key in self.db.keys[1:]:
            assert self.vm.ask("revoke", actor=key.actor)["result"] == "removed"

    def append(self, args):
        grant = self.db.grant(self.key)
        assert grant["base"] == args["base"] and len(args["body"].encode()) <= 640
        cmd = self.db.command(self.key, grant, **args)
        reply = self.db.send(self.key, cmd)
        self.db.record(cmd, reply)
        return reply

    def rows(self):
        return self.db.audit(self.db.rows)

    def lookup(self, question):
        # Compare both immutable document IDs against the signed lookup results.
        pair = self.db.rows[-2:]
        if len(pair) != 2 or pair[0]["reference"] != question:
            return False
        for row in pair:
            reply = self.db.lookup(self.key, row)
            if (
                reply.get("doc") != row["_docID"]
                or reply.get("revision") != row["revision"]
            ):
                return False
        return True


class Workspace:
    def __init__(self, stack, stage, native):
        self.root = Path.cwd()
        self.binary = stage / "decision-owner"
        self.lock = Lock()
        self.native = native
        self.shell = Shell(stack, stage, native.root)
        self.journal = Journal(stack)
        self.events = []
        self.cut = False
        self.boots = []
        self.proc = None
        stack.callback(self.stop)
        self.start()

    def stop(self):
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait(timeout=3)
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc = None

    def start(self):
        initial = dict(
            session=self.native.session,
            epoch=self.shell.rig.epoch,
            rows=self.journal.rows(),
        )
        self.proc = sp.Popen(
            [self.binary], stdin=sp.PIPE, stdout=sp.PIPE, text=True, env={}
        )
        state = self.exchange(initial)
        assert state["result"] == "ok"
        self.boots.append(dict(records=state["records"], phase=state["phase"]))
        return state

    def exchange(self, message):
        while True:
            print(json.dumps(message), file=self.proc.stdin, flush=True)
            reply = json.loads(self.proc.stdout.readline())
            if "method" not in reply:
                return reply
            method, args = reply["method"], reply["args"]
            if method == "review":
                message = self.native.review()
            elif method == "current":
                message = self.native.current()
            elif method == "append":
                message = self.journal.append(args)
            elif method == "lookup":
                message = self.journal.lookup(args)
            elif method == "answer":
                message = self.native.finish(args)
                if self.cut:
                    # The tool actually ran, but no outcome made it back to Rust.
                    self.cut = False
                    self.stop()
                    self.journal.vm.stop()
                    return None
            elif method == "inspect":
                message = self.native.reinspect(args)
            else:
                raise ValueError(method)

    def request(self, client, msg):
        with self.lock:
            started = monotonic()
            s = self.shell
            # The ingress supplies the channel. A client cannot supply a role,
            # storage command, terminal input, parked state or recovery callback.
            if self.proc is None:
                return None
            state = self.exchange(
                dict(msg, client=client, parked=s.parked, narrow=s.narrow)
            )
            if state is not None:
                result = state["result"]
                if result in ("history", "live", "park", "resume", "verify"):
                    assert result == msg["op"] and client == "desktop"
                    s.action(result, state)
                    state["result"] = "ok"
                state.update(parked=s.parked, narrow=s.narrow)
                if client == "desktop":
                    state.update(
                        shell=s.pid,
                        terminal="" if s.parked else s.refresh(),
                        history=s.pty.fetch(s.copy).decode() if s.narrow else "",
                    )
            if msg["op"] != "state":
                self.events.append(
                    dict(
                        client=client,
                        op=msg["op"],
                        ms=round(1000 * (monotonic() - started), 2),
                        result=state["result"] if state else "cut",
                        records=len(self.journal.db.rows),
                    )
                )
            return state

    def recover(self):
        with self.lock:
            self.stop()
            self.journal.vm.stop()
            assert self.journal.db.start() == "ready"
            return self.start()
