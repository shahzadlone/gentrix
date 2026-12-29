"""External witnesses only. No server callback, PTY protocol or approval writer here."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
from select import select
import shutil
import hashlib
import signal
import socket
import subprocess as sp
import sys
from threading import Event
from uuid import uuid4
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ownership.gents import trial

ROOT = Path.cwd()
STAGE, MODEL, VT, OUT = map(Path, sys.argv[1:5])
CASE = sys.argv[5]


def ms(start):
    return round((monotonic() - start) * 1000, 3)


def call(space, op="state", *, client="desktop", **fields):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(65)
        s.connect(f"{client}.sock")
        s.sendall(json.dumps(dict(space=space, op=op, **fields)).encode() + b"\n")
        with s.makefile("rb") as f:
            line = f.readline()
            if not line:
                raise EOFError(op)
            return json.loads(line)


def do(s, op, expected="ok", **args):
    if op in ("new", "split") and "allocation" not in args:
        args["allocation"] = uuid4().hex
    v = call(s["space"], op, epoch=s["epoch"], **args)
    assert v["result"] == expected, (op, expected, v)
    return v


def pane(s, tab=1, index=0):
    return s["tabs"][tab - 1]["panes"][index]


def output(space, mark, tab=1, index=0):
    def check():
        s = call(space)
        if mark in pane(s, tab, index)["text"].splitlines():
            return s
        sleep(0.002)

    until = monotonic() + 4
    while monotonic() < until:
        if s := check():
            return s
    raise AssertionError((mark, call(space)))


def echo(s, n, overlaps=None):
    t = monotonic()
    sent = do(s, "run", tab=1, pane=0, text=f"printf 'observed:%d\\n' $(({n}+7))")
    got = output(s["space"], f"observed:{n + 7}")
    assert pane(got)["shell"] == pane(s)["shell"] and got["epoch"] == s["epoch"]
    elapsed = ms(t)
    if (
        overlaps is not None
        and sent["operation"]
        and sent["operation"] == got["operation"]
    ):
        overlaps.setdefault(sent["operation"], []).append(elapsed)
    return elapsed


def during(s, start, base, interval=0.023):
    """Run the operation on the long-lived thread, sample a shell in parallel.

    Gents runs under bwrap --die-with-parent: it must outlive the sampler's
    worker thread. The sampler has no lifecycle responsibilities.
    """
    done = Event()
    overlaps = {}

    def sample():
        attempts = []
        while not done.is_set():
            stamp = monotonic()
            elapsed = echo(s, base + len(attempts), overlaps)
            attempts.append((stamp, elapsed, monotonic()))
            done.wait(interval)
        return attempts

    with ThreadPoolExecutor(1) as pool:
        begin = monotonic()
        job = pool.submit(sample)
        try:
            value = start()
        finally:
            end = monotonic()
            done.set()
        samples = [
            elapsed
            for stamp, elapsed, finish in job.result()
            if stamp >= begin and finish <= end
        ]
        assert samples, base
        return value, dict(
            window_ms=round((end - begin) * 1000, 3),
            roundtrips_ms=samples,
            space=s["space"],
            enclosed_ms=overlaps,
        )


def cut_process(path):
    # Disposable PID namespace. Bind the PID and wait for actual death.
    pid = int(path.read_text())
    fd = os.pidfd_open(pid)
    try:
        assert os.path.samefile(f"/proc/{pid}/exe", STAGE / "owner-candidate")
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        assert select([fd], [], [], 5)[0]
    finally:
        os.close(fd)
    return pid


class Lab:
    def __init__(self, stack):
        self.stack = stack
        trial.setup(stack, Path(os.environ["GENTS"]), MODEL, VT, OUT)
        self.node = trial.Node(stack)
        self.watch = trial.Audit(stack)
        Path("scope.json").write_text(json.dumps(self.node.scope))
        self.log = stack.enter_context(open("runtime.log", "wb"))
        self.launch("init")

    def launch(self, mode):
        t = monotonic()
        env = dict(os.environ, GENTS_PID=str(self.node.runtime.pid))
        if mode == "init" and CASE in ("before", "after", "both"):
            env["GENTRIX_LAB_CUT"] = "after" if CASE == "both" else CASE
        self.proc = sp.Popen(
            [STAGE / "runtime", mode],
            env=env,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=self.log,
        )
        self.stack.callback(self.proc.wait, 5)
        self.stack.callback(self.proc.kill)
        assert (
            select([self.proc.stdout], [], [], 35)[0]
            and self.proc.stdout.readline() == b"ready\n"
        )
        self.alpha = call("alpha")
        assert self.alpha["session"] == self.node.session
        return ms(t)

    def restart_gents(self):
        t = monotonic()
        self.node.start(self.stack)
        assert (
            self.node.session_doc()["requester_did"]
            == self.node.workspace["requesterDid"]
        )
        return ms(t)

    def isolated_failure(self):
        a = do(self.alpha, "review")
        b = call("beta")
        choice = dict(
            question=a["question"], fingerprint=a["fingerprint"], choice="once"
        )
        assert a["phase"] == "pending"
        assert (
            do(a, "decide", "stale", **(choice | dict(fingerprint="0" * 64)))["records"]
            == 0
        )
        if CASE == "pending":
            self.node.runtime.kill()
            self.node.runtime.wait(5)
            assert do(a, "decide", "stale", **choice)["records"] == 0
            restarted = self.restart_gents()
            assert do(a, "decide", "stale", **choice)["records"] == 0
            self.proc.kill()
        else:
            try:
                do(a, "decide", **choice)
            except EOFError:
                pass
            else:
                raise AssertionError("decision reply escaped cut")
            restarted = None
        assert self.proc.wait(5) == -signal.SIGKILL
        if CASE == "both":
            self.node.runtime.kill()
            self.node.runtime.wait(5)
            # Export only the stopped pre-reconciliation image. Never reuse
            # a catalog repaired by the host-side restart for the guest test.
            disk = Path("disk")
            disk.mkdir()
            for folder in ("node", "work"):
                shutil.copytree(
                    folder,
                    disk / folder,
                    symlinks=True,
                    ignore=lambda base, names: [
                        n for n in names if (Path(base) / n).is_socket()
                    ],
                )
            for space in ("alpha", "beta", "gamma"):
                shutil.copytree(Path(space) / "catalog", disk / space / "catalog")
                for file in ("service.pem", "witness"):
                    shutil.copyfile(Path(space) / file, disk / space / file)
            shutil.copyfile("scope.json", disk / "scope.json")
            proposal = json.loads(Path("request.json").read_text())
            assert (
                proposal["question"] == a["question"]
                and proposal["session"] == a["session"]
            )
            proposal.update(
                epoch=a["epoch"],
                fingerprint=a["fingerprint"],
                sha=hashlib.sha256((disk / "work/leaf.txt").read_bytes()).hexdigest(),
            )
            (disk / "request.json").write_text(json.dumps(proposal))
            restarted = self.restart_gents()
        boot = self.launch("serve")
        s = self.alpha
        assert (
            s["phase"] == "uncertain"
            and s["epoch"] == a["epoch"]
            and pane(s)["shell"] == pane(a)["shell"]
        )
        assert s["records"] == int(CASE != "pending")
        assert do(s, "review", "blocked")["phase"] == "uncertain"
        assert (
            do(s, "decide", "blocked" if CASE == "pending" else "unknown", **choice)[
                "phase"
            ]
            == "uncertain"
        )
        found = call("alpha", "reconcile", epoch=s["epoch"])
        expected = {
            "after": "saved",
            "before": "unknown",
            "pending": "blocked",
            "both": "saved",
        }
        assert found["result"] == expected[CASE], found
        witness = self.watch.sample()
        assert witness["events"] == (
            ["create", "modify", "close-write"] if CASE in ("after", "both") else []
        )
        if found["result"] == "saved":
            assert found["phase"] == "verified"
            assert witness["sha256"] == found["sha"] and found["records"] == 2
            assert do(s, "reconcile", "blocked")["records"] == 2
            assert (
                do(s, "lookup", "saved", question=s["question"])["sha"] == found["sha"]
            )
        else:
            assert found["phase"] == "uncertain" and found["records"] == s["records"]
            assert not found["sha"]
        assert self.node.proxy.choices == 1
        return dict(
            cut=CASE,
            restart_ms=boot,
            gents_restart_ms=restarted,
            question=a["question"],
            before=s["phase"],
            after=found["phase"],
            records=[s["records"], found["records"]],
            witness=witness,
            echo_ms=echo(b, 765),
            turns=self.node.proxy.choices,
        )

    def journey(self):
        import desktop, remote

        b = call("beta")
        a = self.alpha
        assert len({a["epoch"], b["epoch"], call("gamma")["epoch"]}) == 3
        assert call("beta", "run", client="phone", text="exit") == dict(
            result="blocked"
        )
        assert (
            call("alpha", "state", client="phone").keys().isdisjoint({"epoch", "tabs"})
        )
        ui = desktop.exercise(STAGE, ROOT, OUT)
        deny = call("alpha")
        assert (
            deny["phase"] == "denied"
            and deny["records"] == 2
            and self.watch.sample()["events"] == []
        )
        assert (
            deny["question"] == ui["question"]
            and do(deny, "audit")["phase"] == "denied"
        )
        windows = {
            "baseline": dict(
                space="alpha", roundtrips_ms=[echo(a, i) for i in range(24)]
            )
        }

        # The same actor admits input, reads and layout changes throughout a turn.
        def review():
            with ThreadPoolExecutor(20) as burst:
                pending = burst.submit(do, a, "review")
                trial.until(lambda: self.node.proxy.choices == 2, "tool turn")
                requests = [burst.submit(call, "alpha") for _ in range(19)]
                assert all(f.result()["operation"] == "review" for f in requests)
                do(a, "review", "busy")
                do(a, "park", "blocked", tab=1)
                grown = do(a, "split", tab=1)
                assert grown["operation"] == "review" and pane(grown, 1, 1)["shell"]
                return pending.result()

        pending, windows["review"] = during(a, review, 1000)
        assert windows["review"]["enclosed_ms"]["review"]
        assert len(pending["tabs"][0]["panes"]) == 2
        assert pending["question"] != deny["question"] and pending["phase"] == "pending"
        assert do(pending, "park", "blocked", tab=1)["phase"] == "pending"
        assert (
            do(
                pending,
                "decide",
                "stale",
                question=deny["question"],
                fingerprint=deny["fingerprint"],
                choice="once",
            )["records"]
            == 2
        )
        remote_proof, windows["phone"] = during(
            a, lambda: remote.exercise(STAGE, ROOT, OUT), 2000
        )
        assert windows["phone"]["enclosed_ms"]["decide"]
        saved = call("alpha")
        assert saved["question"] == remote_proof["question"] == pending["question"]
        assert saved["sha"] == remote_proof["sha"] and saved["records"] == 4
        assert (
            do(saved, "lookup", "unknown", question=saved["question"])["phase"]
            == "verified"
        )
        assert self.node.proxy.choices == 2
        check = self.watch.sample()
        assert (
            check["events"] == ["create", "modify", "close-write"]
            and check["sha256"] == saved["sha"]
        )
        do(saved, "run", tab=1, pane=0, text="sha256sum leaf.txt | cut -d ' ' -f 1")
        output("alpha", saved["sha"])
        assert do(saved, "audit")["detail"] == "confirmed"
        self.node.runtime.kill()
        self.node.runtime.wait(5)
        assert do(saved, "audit", "unknown")["records"] == 4
        restart_ms, windows["gents"] = during(b, self.restart_gents, 4000)
        assert self.node.runtime.poll() is None
        audit = do(saved, "audit")
        assert audit["detail"] == "confirmed" and audit["sha"] == saved["sha"]
        assert self.node.proxy.choices == 2
        assert self.watch.read_events() == []
        # Admission disappears independently. This should revoke input, not the shell.
        c = call("gamma")
        assert (
            len(c["tabs"]) == 2 and len(c["tabs"][0]["panes"]) == 2 and c["active"] == 1
        )
        node = Path("gamma/node.pid")
        old = cut_process(node)
        t = monotonic()
        assert (
            pane(call("gamma"))["shell"] == pane(c)["shell"]
            and int(node.read_text()) != old
        )
        admit = ms(t)
        do(c, "resize", tab=1, pane=1, cols=93, rows=28)
        do(c, "run", tab=1, pane=1, text="stty size")
        output("gamma", "28 93", 1, 1)
        before = do(c, "freeze", tab=1, pane=1)["detail"]
        parked = do(c, "park", tab=1)
        assert parked["active"] == 2 and all(
            p["parked"] and not p["text"] for p in parked["tabs"][0]["panes"]
        )
        do(c, "run", "blocked", tab=1, pane=0, text="exit")
        self.proc.kill()
        self.proc.wait(5)
        boot = self.launch("serve")
        assert (
            self.alpha["records"] == 4
            and pane(self.alpha, 1, 1)["shell"] == pane(pending, 1, 1)["shell"]
            and self.alpha["sha"] == saved["sha"]
            and pane(self.alpha)["shell"] == pane(a)["shell"]
        )
        assert call("gamma")["tabs"] == parked["tabs"]
        recovered = do(c, "recover", tab=1)
        assert pane(recovered, 1, 1)["shell"] == pane(c, 1, 1)["shell"]
        after = do(c, "freeze", tab=1, pane=1)["detail"]
        assert before["text"] == after["text"] and before["offset"] == after["offset"]

        def lose_keeper():
            cut_process(Path("gamma/keeper.pid"))
            down = call("gamma")
            assert down["result"] == "offline" and down["epoch"] == c["epoch"]
            do(c, "run", "offline", tab=1, pane=1, text="exit")
            assert call("gamma", "restart", epoch=b["epoch"])["result"] == "stale"
            fresh = do(c, "restart")
            assert (
                fresh["epoch"] != c["epoch"]
                and pane(fresh)["shell"] != pane(c)["shell"]
            )
            assert "28 93" not in pane(fresh, 1, 1)["text"]
            do(c, "run", "stale", tab=1, pane=1, text="exit")
            do(fresh, "restart", "blocked")
            echo(fresh, 865)
            return dict(
                old=c["epoch"],
                new=fresh["epoch"],
                old_shell=pane(c)["shell"],
                new_shell=pane(fresh)["shell"],
            )

        keeper, windows["keeper"] = during(b, lose_keeper, 6000, interval=0.004)
        assert do(self.alpha, "audit")["detail"] == "confirmed"
        assert self.watch.read_events() == [] and self.node.proxy.choices == 2
        return dict(
            ui=ui,
            remote=remote_proof,
            windows=windows,
            denied=deny["question"],
            witness=check,
            model_requests=self.node.proxy.choices,
            admission_ms=admit,
            gents_ms=restart_ms,
            audit=audit["detail"],
            restore_ms=boot,
            frozen_bytes=after["bytes"],
            keeper=keeper,
        )


if __name__ == "__main__":
    if not __debug__ or os.getuid() == 0 or os.getpid() != 1:
        raise RuntimeError("use the isolated runner")
    with ExitStack() as stack:
        if CASE in (
            "demand",
            "guests",
            "allocation",
            "visible",
            "fixed",
            "returning",
            "checkpoint",
            "scale",
        ):

            def start(mode, cut=""):
                proc = sp.Popen(
                    [STAGE / "runtime", mode],
                    env=dict(os.environ, GENTRIX_LAB_CUT=cut),
                    stdout=sp.PIPE,
                    stderr=stack.enter_context(open("runtime.log", "ab")),
                )
                stack.callback(proc.wait, 5)
                stack.callback(proc.kill)
                assert (
                    select([proc.stdout], [], [], 35)[0]
                    and proc.stdout.readline() == b"ready\n"
                )
                return proc

            proc = start("init")
            if CASE == "allocation":
                from allocation import measure

                evidence = measure(proc, start, call, do, output, cut_process)
            elif CASE in ("visible", "fixed"):
                if CASE == "fixed":
                    os.environ["GENTRIX_FIXED_POLL"] = "1"
                from visible.trial import exercise

                evidence = exercise(
                    STAGE, ROOT, OUT, proc, start, call, do, pane, output
                )
            elif CASE == "returning":
                from returning.trial import exercise

                evidence = exercise(
                    STAGE, ROOT, OUT, proc, start, call, do, cut_process
                )
            elif CASE == "scale":
                from scale.trial import exercise

                evidence = exercise(STAGE, ROOT, OUT, proc, start, call, do, output)
            elif CASE == "checkpoint":
                from checkpoint.trial import exercise

                evidence = exercise(STAGE, proc, start, call, do, output)
            elif CASE == "guests":
                from guests.trial import exercise

                evidence = exercise(STAGE, ROOT, OUT)
            else:
                from demand import measure

                evidence = measure(proc, start, call, do, output, cut_process)
        elif CASE in ("pressure", "conversation", "dispatch"):
            if CASE == "dispatch":
                from dispatch.trial import exercise
            elif CASE == "conversation":
                from conversation.trial import exercise
            else:
                from pressure.pressure import exercise

            evidence = exercise(
                Lab, stack, STAGE, MODEL, ROOT, OUT, call, do, pane, output
            )
        else:
            lab = Lab(stack)
            evidence = lab.journey() if CASE == "journey" else lab.isolated_failure()
    if CASE == "journey":
        for line in Path("runtime.log").read_text().splitlines():
            if line.startswith("Independent audit:"):
                print(line[:350])
    (OUT / "results.json").write_text(json.dumps(evidence, indent=2) + "\n")
