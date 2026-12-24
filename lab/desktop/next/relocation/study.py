"""Offline Draft cutover controlled from the five bounded presenters."""

import ctypes
import json
import os
import random
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from time import monotonic

from nodes import BAY, Node, ms, sha

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / group) for group in ("selection", "remote")] + [
    str(HERE.parents[1] / "integrated")
]
from measure import Surface
from presenter import CLIENTS, presenter
from snapshot import request

MIB = 1 << 20
SEED = b"field station\n"
DRAFT = SEED + b"draft survey\n"
CHECK = 'cat ledger "$HOME/note"; sha256sum samples'


def verify_point(node, name, point):
    assert node.cli("checkpoint", "verify", point, "--id", name) == "verified " + point


def download(node, target, expected):
    reply, data = request(node.env, "download", target=target, path="ledger")
    assert reply["state"] == expected
    assert data == (DRAFT if expected == "collected" else b"")
    if not data:
        assert not reply["bundle"]
    return reply["state"]


class Source(Node):
    def __init__(self, root):
        super().__init__(root)
        seed = root / "seed"
        seed.mkdir()
        (seed / "ledger").write_bytes(SEED)
        (seed / "samples").write_bytes(random.Random(304).randbytes(MIB + 193))
        self.expected = [
            "field station",
            "draft survey",
            "private",
            sha(seed / "samples") + "  samples",
        ]
        self.ident = self.cli(
            "enroll",
            "survey",
            "--from",
            seed,
            "--quiesced",
            "--network",
            "off",
            "--yes",
        )
        self.key = root / "key"
        self.cli("keygen", self.key)
        self.archive = root / "snapshot.bay"
        export = ["export", "--id", "survey", "--key", self.key, "--out", self.archive]
        self.cli(
            "exec",
            "survey",
            "--",
            "bash",
            "-ec",
            'echo draft survey >> ledger; echo private > "$HOME/note"',
        )
        reply, _ = request(self.env, "inspect", workspace=self.ident)
        self.target = reply["target"]
        assert self.target["workspace"] == self.ident
        live = {}
        extracted = root / "running"
        self.cli("start", "survey")
        try:
            assert self.status("survey")["phase"] == "running"
            observed, _ = request(self.env, "inspect", workspace=self.ident)
            live["inspect"] = observed["state"]
            assert not observed["target"]
            live["pinned_download"] = download(self, self.target, "capacity")
            live["exec_busy_rc"] = self.cli(
                "exec", "survey", "--", "cat", "ledger", reject="busy:"
            )
            live["export_busy_rc"] = self.cli(*export, reject="busy:")
            assert not self.archive.exists()
            tick = self.cli("checkpoint", "--label", "running", "--id", "survey")
            live["extract_busy_rc"] = self.cli(
                "checkpoint",
                "extract",
                tick,
                "--out",
                extracted,
                "--id",
                "survey",
                reject="busy:",
            )
            assert not extracted.exists()
            live["phase_after_checkpoint"] = self.status("survey")["phase"]
        finally:
            self.cli("stop", "survey")
        verify_point(self, "survey", tick)
        self.cli("checkpoint", "extract", tick, "--out", extracted, "--id", "survey")
        assert (extracted / "ledger").read_bytes() == DRAFT
        assert sha(extracted / "samples") == sha(seed / "samples")
        live["checkpoint_extracted"] = True
        live["stopped_download"] = download(self, self.target, "collected")
        self.prior = root / "previous.bay"
        self.cli(*export[:-1], self.prior)
        self.point = self.cli(
            "checkpoint", "--save-anyway", "--label", "handover", "--id", "survey"
        )
        self.points = self.data("checkpoint", "list", "--id", "survey")
        assert self.points[0]["id"] == self.point
        for point in self.points:
            verify_point(self, "survey", point["id"])
        self.cli(*export)
        self.pin = sha(self.archive)
        receipt = self.data("verify", "--receipt", "--key", self.key, self.archive)
        assert receipt["backup_sha256"] == self.pin and receipt["verified"][
            "projects"
        ] == [self.ident]
        self.evidence = {
            "bay": sha(BAY),
            "live": live,
            "bytes": self.archive.stat().st_size,
            "source_points": len(self.points),
            "sample_sha256": sha(seed / "samples"),
        }

    def retained(self):
        assert self.status("survey")["phase"] == "stopped"
        assert (self.root / "seed/ledger").read_bytes() == SEED
        assert sha(self.archive) == self.pin
        verify_point(self, "survey", self.point)
        download(self, self.target, "collected")


def interrupt(command, payload):
    # Wait for an actual write in the second invocation, not a guessed startup delay.
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        if libc.inotify_add_watch(fd, os.fsencode(payload), 2) < 0:  # IN_MODIFY
            raise OSError(ctypes.get_errno(), "inotify_add_watch")
        with subprocess.Popen(
            command, start_new_session=True, stdin=subprocess.DEVNULL
        ) as proc:
            try:
                assert select.select([fd], [], [], 8)[0], "receiver did not write"
            finally:
                os.killpg(proc.pid, signal.SIGKILL)
                assert proc.wait(timeout=3) == -signal.SIGKILL
    finally:
        os.close(fd)
    return payload.stat().st_size


class Receiver(Node):
    def __init__(self, root, src):
        super().__init__(root)
        assert self.owner != src.owner
        self.src = src
        self.ident = str(uuid.uuid4())
        self.payload = root / (".bay-transfer-" + self.ident) / "payload"
        self.copy = root / "clone.bay"
        self.command = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib",
            "/lib64",
            "--symlink",
            "usr/bin",
            "/bin",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            BAY,
            "/bay",
            "--bind",
            root,
            "/node",
            "--ro-bind",
            src.archive,
            "/carrier",
            "--ro-bind",
            src.key,
            "/key",
            "--chdir",
            "/node",
            "--clearenv",
            "--setenv",
            "HOME",
            "/node",
            "--setenv",
            "PATH",
            "/usr/bin:/bin",
            "--setenv",
            "BAY_HOME",
            "/node/b",
        ]

    def transfer(self, *args, thin=False, pin=True, reject=None, kill=False):
        cmd = self.command.copy()
        if thin:
            cmd += ["--perms", "0700", "--size", str(64 * MIB), "--tmpfs", "/thin"]
        cmd += [
            "--",
            "/bay",
            "transfer",
            "--key",
            "/key",
            "--out",
            "/thin/clone.bay" if thin else "/node/clone.bay",
        ]
        if pin:
            cmd += ["--sha256", self.src.pin]
        cmd += [*args, "/carrier"]
        if kill:
            return interrupt(cmd, self.payload)
        p = subprocess.run(
            cmd,
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if reject:
            assert (
                p.returncode == 1 and reject in p.stderr and not self.copy.exists()
            ), p
            return p.returncode
        assert p.returncode == 0, p.stderr
        report = json.loads(p.stdout)
        assert report.pop("transfer_id") == self.ident
        return report

    def clone(self, result, view):
        start = monotonic()
        src = self.src
        resume = ["--resume", self.ident]
        result["space_rc"] = self.transfer(thin=True, reject="256 MiB reserve")
        view.step("64 MiB target", "Reserve refused   /   switch volume")
        initial = self.transfer("--begin", self.ident, "--max-chunks", "1")
        assert initial["verified_bytes"] == MIB and initial["phase"] == "paused"
        result["initial"] = initial
        view.step("Full volume", "1 MiB verified   /   paused")
        result["killed_at"] = self.transfer(
            *resume, "--bytes-per-second", str(4 * MIB), kill=True
        )
        assert (
            MIB < result["killed_at"] < initial["total_bytes"]
            and not self.copy.exists()
        )
        src.retained()
        result["missing_pin_rc"] = self.transfer(
            *resume, "--inspect", pin=False, reject="does not match"
        )
        inspection = self.transfer(*resume, "--inspect")
        assert inspection["phase"] == "paused" and inspection["copied_bytes"] == 0
        assert MIB <= inspection["verified_bytes"] <= result["killed_at"]
        result["restart"] = inspection
        view.step(
            "Receiver lost",
            f"Restart   /   {inspection['verified_bytes']:,} B verified",
        )
        with self.payload.open("r+b") as f:
            bad = bytes([f.read(1)[0] ^ 1])
            f.seek(0)
            f.write(bad)
        result["damage_rc"] = self.transfer(*resume, reject="checksum check")
        assert self.data("list", "--json") == []
        view.step(
            "Altered staging", "Resume blocked   /   no publication", capture="refusal"
        )
        repair = self.transfer(*resume, "--repair")
        assert repair["phase"] == "complete" and repair["repaired_bytes"] == MIB
        assert sha(self.copy) == src.pin
        replay = self.transfer(*resume)
        assert replay["phase"] == "complete" and replay["copied_bytes"] == 0
        result.update(repair=repair, replay=replay, transfer_path_ms=ms(start))
        view.step("Explicit repair", "1 MiB replaced   /   replay copied 0 B")

        # Same key and workspace, different saved history. Authentication alone
        # cannot select the reviewed revision.
        assert self.data("verify", "--key", src.key, src.prior)["projects"] == [
            src.ident
        ]
        result["older_archive_rc"] = self.cli(
            "verify",
            "--key",
            src.key,
            "--sha256",
            src.pin,
            src.prior,
            reject="SHA-256 differs",
        )
        fork = ["fork", "reserve", "--key", src.key, "--sha256", src.pin, self.copy]
        budget = [*fork, "--budget", "1024"]
        review = self.data(*budget, "-n")
        result["budget_rc"] = self.cli(
            *budget, "--confirm", review["plan_id"], reject="checkpoint budget"
        )
        assert self.data("list", "--json") == []
        view.step("1 KiB history cap", "Fork refused   /   source retained")
        foreign = src.data(*fork, "-n")
        local = self.data(*fork, "-n")
        assert (
            foreign["fork"]["owner"]
            == src.owner
            != local["fork"]["owner"]
            == self.owner
        )
        assert (
            local["fork"]["source"] == src.ident and local["fork"]["network"] == "off"
        )
        result["foreign_review_rc"] = self.cli(
            *fork, "--confirm", foreign["plan_id"], reject="fork review expired"
        )
        assert self.data("list", "--json") == []
        view.step("Foreign review", "Refused   /   local approval required")
        start = monotonic()
        clone = self.cli(*fork, "--confirm", local["plan_id"])
        result["fork_ms"] = ms(start)
        state = self.status("reserve")
        assert state["id"] == clone != src.ident and state["network"] == "off"
        assert (
            state["phase"] == "stopped"
            and state["entry_kind"] == "shell"
            and not state["binding"]
        )
        result["foreign_binding"] = download(self, src.target, "setup_failed")
        local_target, _ = request(self.env, "inspect", workspace=clone)
        result["local_binding"] = download(self, local_target["target"], "collected")
        view.step("Private clone", "New identity   /   no host binding")
        history = self.data("ancestry", "--id", "reserve")
        assert history["source"] == src.ident and history["points"] == src.points
        extracted = self.root / "extracted"
        extracted.mkdir(mode=0o700)
        self.cli("ancestry", "--id", "reserve", src.point, "--out", extracted)
        assert (extracted / "ledger").read_bytes() == DRAFT and sha(
            extracted / "samples"
        ) == src.evidence["sample_sha256"]
        verify_point(self, "reserve", "origin")
        result["ancestry_points"] = len(history["points"])
        view.step("History restored", "Checkpoint bytes and Beginning verified")
        start = monotonic()
        answer = self.cli(
            "exec", "reserve", "--", "bash", "-ec", CHECK + "; echo clone >> ledger"
        )
        result["cold_exec_ms"] = ms(start)
        assert (
            answer.splitlines() == src.expected
            and self.status("reserve")["phase"] == "stopped"
        )
        view.step("Cold launch", "Project, samples and private home match")
        start = monotonic()
        again = self.cli("exec", "reserve", "--", "cat", "ledger")
        result["restart_exec_ms"] = ms(start)
        assert again == (DRAFT + b"clone\n").decode().strip()
        src.retained()
        result["source_checks"] = ["after receiver kill", "after clone restart"]
        view.step(
            "Cold restart",
            "Clone edit survived   /   source unchanged",
            capture="recovery",
        )


class Journey:
    def __init__(self, view, out, app):
        self.view, self.out, self.app = view, out, app
        self.rows = [" "] * 12
        self.rows[0] = (
            " 01       Survey Draft                  Stopped   /   checkpoint verified"
        )
        self.index = 0
        self.events = []

    def frame(self):
        return (
            "\t".join(
                [
                    str(self.index),
                    "Gentrix   /   Relocate survey                         Process Draft   ·   offline",
                    " Step     Boundary                      Observation",
                    "Source   /   retained                  Target   /   independent registry",
                    *self.rows,
                    "Enter   Continue reviewed drill              No source retirement"
                    if self.index < 11
                    else "Complete   /   Two independent Drafts        No source retirement",
                ]
            )
            + "\n"
        )

    def step(self, title, text, capture=None):
        self.index += 1
        self.rows[self.index] = f" {self.index + 1:02}       {title:<30}{text}"
        start = monotonic()
        size = self.view.send(self.frame())
        self.view.wait(self.index)
        self.events.append(
            {"boundary": title, "frame_bytes": size, "highlight_ms": ms(start)}
        )
        if capture and os.environ["GENTRIX_BACKEND"] == "gpu":
            self.view.screen.grab(0, 0, 960, 644).save(
                self.out / f"{self.app}-{capture}.webp", lossless=True
            )
        if self.index < 11:
            self.events[-1]["intent"] = self.view.key("Return")


def main(out):
    if not __debug__ or os.environ["DISPLAY"] != os.environ.get(
        "GENTRIX_PRIVATE_DISPLAY"
    ):
        raise RuntimeError("use integrated/measure.sh --relocation")
    clients = {}
    screen = Surface()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        src = Source(root / "source")
        apps = CLIENTS if os.environ["GENTRIX_BACKEND"] == "gpu" else reversed(CLIENTS)
        for app in apps:
            receiver = Receiver(root / app, src)
            journey = Journey(None, out, app)
            with presenter(screen, app, journey.frame()) as view:
                journey.view = view
                data = {"start_intent": view.key("Return"), "events": journey.events}
                receiver.clone(data, journey)
                assert journey.index == 11
                clients[app] = data
            shutil.rmtree(receiver.root)
            print(app, data["killed_at"], data["cold_exec_ms"], flush=True)
        assert (
            src.cli("exec", "survey", "--", "bash", "-ec", CHECK).splitlines()
            == src.expected
        )
        src.evidence["final_source_exec"] = "original project and home verified"
    screen.conn.close()
    (out / "results.json").write_text(
        json.dumps({"source": src.evidence, "clients": clients}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
