"""Replace a live UI around a fixed keeper, viewport and session. Isolated seat only."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess as sp
import sys
from time import sleep
from types import SimpleNamespace

import layers

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "surface"), str(HERE.parents[3])]
from client import Client, NAMES, Shells, Surface, button, changes, clipboard
from keeper.trial import Stream


def activate(prefix, version):
    link = prefix / "next"
    link.symlink_to(f"releases/{version}")
    link.replace(prefix / "current")


def admit(owner, protocol):
    # Read-only preflight on a fresh socket; never guess at a fallback dialect.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(str(owner.directory / "view"))
        sock.sendall(f"{protocol} 1 {owner.epoch}\n".encode())
        with sock.makefile("rb") as rx:
            reply = rx.readline().decode().split()
    if reply[0] == "screen" and reply[1] == owner.epoch:
        return True
    assert reply == ["join-first"]
    return False


def update(owner, prefix, archive, version):
    stage = prefix / "staging"
    stage.mkdir()
    try:
        extraction = sp.run(["bsdtar", "-xf", archive, "-C", stage])
        if extraction.returncode:
            return "unpack failed"
        if not admit(owner, (stage / "protocol").read_text().strip()):
            return "incompatible"
        stage.rename(prefix / "releases" / version)
        activate(prefix, version)
        return "activated"
    finally:
        if stage.exists():
            shutil.rmtree(stage)


@contextmanager
def installed(path, env):
    with sp.Popen(path, stdin=sp.PIPE, stdout=sp.PIPE, cwd=env["HOME"], env=env) as proc:
        try:
            assert Path(f"/proc/{proc.pid}/exe").resolve() == path.resolve()
            yield proc
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=6)
            finally:
                if proc.poll() is None:
                    proc.kill()
        if proc.returncode:
            raise RuntimeError(f"{path.name}: exit {proc.returncode}")


def exercise_editor(c, expected):
    c.editor(0)
    c.keys(*("space" if key == " " else key for key in expected))
    while True:
        edit = c.receive("edit", timeout=2)
        assert edit and edit.startswith("edit 0 ")
        draft = edit.removeprefix("edit 0 ")
        if draft == expected:
            break
    c.keys("Control_L+a", "Control_L+c")
    assert clipboard() == draft
    assert draft not in c.owner.request("capture", 0)
    return draft


def client_env(home, icd):
    home.mkdir()
    return {
        **layers.CLEAN,
        **{key: os.environ[key] for key in ("DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")},
        "HOME": str(home),
        "XDG_SESSION_TYPE": "x11",
        "QT_QPA_PLATFORM": "xcb",
        "LIBGL_ALWAYS_SOFTWARE": "1",
        "VK_DRIVER_FILES": str(icd),
        "WINIT_X11_SCALE_FACTOR": "1",
        "LP_NUM_THREADS": "2",
    }


def job_control(owner, stack):
    rig = SimpleNamespace(root=owner.directory, stack=stack, epoch=owner.epoch)
    observer = Stream(rig, pane=1, observer=True)
    owner.request(
        "send", 1,
        data=b"bash -c 'echo worker:$$; n=0; while read -r k && [[ $k == next ]]; do echo step:$((++n)):$$; done'\r",
    )
    first = observer.expect("worker:", lambda s: s.fg > 0 and s.fg != s.shell and f"worker:{s.fg}" in s.text)

    def step(n):
        owner.request("send", 1, data=b"next\r")
        token = f"step:{n}:{first.fg}"
        now = observer.expect(token)
        assert (now.epoch, now.shell, now.fg) == (owner.epoch, first.shell, first.fg)
        return token

    return first.shell, step


def run_ui(out, prefix, screen, icd, name, v2, broken, mismatch):
    headers, selections = [], []
    observed = dict(core=set(), desk=set())
    outcomes = {}
    with ExitStack() as scope:
        owner = Shells.start(prefix.parent / "s", prefix / "common/keeper", 2, prefix.parent)
        scope.callback(owner.request, "stop")
        for side in range(2):
            owner.wait_for(side, "lab $")
            owner.request("resize", side, 64, 29)
        core = scope.enter_context(installed(prefix / "common/view", layers.CLEAN))
        owner.request("send", 0, data='echo "Ridgeline 界 café"\r'.encode())
        owner.wait_for(0, "\nRidgeline 界 café\nlab $")
        shell, step = job_control(owner, scope)
        keeper_pid = int(Path(f"/proc/{shell}/stat").read_text().split()[3])
        assert Path(f"/proc/{keeper_pid}/exe").resolve() == prefix / "common/keeper"
        keeper_libs = layers.mapped(keeper_pid)
        assert set((prefix / "common/lib").iterdir()) <= keeper_libs
        observed["core"] = keeper_libs | layers.mapped(core.pid) | layers.mapped(shell)
        assert admit(owner, (prefix / "current/protocol").read_text().strip())
        draft = "echo cedar"
        for i, revision in enumerate(("1", "2", "1")):
            # The step after a close must finish without a UI attached.
            token = step(1 + i * 2)
            active = prefix / "current"
            assert active.resolve() == prefix / "releases" / revision
            env = client_env(out / f"home-{name}-{i}", icd)
            with installed(active / "desk", env) as proc:
                client = Client(screen, proc, core, owner)
                client.focus()
                client.load(0)
                client.load(1)
                assert token in client.text[1]
                # Select the live output, checking more than the status marker.
                screen.move(690, 111)
                button(screen, True)
                try:
                    for x in range(700, 810, 10):
                        screen.move(x, 111)
                        sleep(0.012)
                finally:
                    button(screen, False)
                client.keys("Control_L+a", "Control_L+c")
                view = clipboard()
                assert token in view and view.rstrip() == client.text[1].rstrip(), (view, client.text[1])
                selections.append(True)
                headers.append(screen.grab(136, 4, 104, 47))
                draft = exercise_editor(client, draft)
                if i == 0:
                    for label, path in (("partial", broken), ("future", mismatch)):
                        outcomes[label] = update(owner, prefix, path, "2")
                        assert active.resolve() == prefix / "releases/1"
                        assert not (prefix / "releases/2").exists() and not (prefix / "staging").exists()
                        client.keys("Control_L+a", "Control_L+c")
                        assert clipboard() == draft
                    assert outcomes == {"partial": "unpack failed", "future": "incompatible"}
                    outcomes["upgrade"] = update(owner, prefix, v2, "2")
                    assert outcomes["upgrade"] == "activated"
                elif i == 1:
                    assert admit(owner, (prefix / "releases/1/protocol").read_text().strip())
                    activate(prefix, "1")
                else:
                    client.keys("Return")
                    reply = client.receive("send", timeout=2)
                    assert reply == f"send 0 {draft}"
                    owner.request("send", 0, data=(reply.removeprefix("send 0 ") + "\r").encode())
                    owner.wait_for(0, "\ncedar\nlab $")
                    client.load(0)
                    assert client.text[0].splitlines().count("cedar") == 1
                # Atomic pointer changes do not switch an already-running executable.
                assert Path(f"/proc/{proc.pid}/exe").resolve() == prefix / "releases" / revision / "desk"
                token = step(2 + i * 2)
                client.load(1)
                assert token in client.text[1]
                if i == 0:
                    observed["desk"] = layers.mapped(proc.pid)
        owner.request("send", 1, data=b"done\r")
        owner.wait_for(1, "\ndone\nlab $")
    changed, reverted = (changes(headers[0], current) for current in headers[1:])
    assert changed > 100 and reverted == 0, (changed, reverted)
    return dict(
        **outcomes, rollback="activated", wordmark_changed_px=changed, rollback_delta_px=reverted,
        selectable=len(selections), worker_steps=6, draft_restores=2, submitted_lines=1,
    ), observed


def candidate(out, base, second, shared, qt, screen, icd, name, electron):
    prefix = out / name / "installed"
    (prefix / "releases").mkdir(parents=True)
    row = dict(common=layers.package(shared, prefix / "common", out / f"{name}-common.tar.zst"))
    if name == "qt":
        row["qt"] = layers.package(qt, prefix / "qt", out / "qt-runtime.tar.zst")
        row["qt"]["inventory"] = sorted(layers.tree(prefix / "qt"))
    first = layers.release(out, base, name, "1")
    staged = layers.release(out, second, name, "2")
    row["first"] = layers.package(first, prefix / "releases/1", out / f"{name}-1.tar.zst")
    activate(prefix, "1")
    v2 = out / f"{name}-2.tar.zst"
    row["second"] = layers.archive(layers.tree(staged), v2)
    broken = out / f"{name}-partial.tar.zst"
    shutil.copyfile(v2, broken)
    os.truncate(broken, broken.stat().st_size // 2)
    mismatch = out / f"{name}-future.tar.zst"
    (staged / "protocol").write_text("join-v2\n")
    layers.archive(layers.tree(staged), mismatch)
    row["exercise"], observed = run_ui(out, prefix, screen, icd, name, v2, broken, mismatch)
    row.update(layers.dependencies(out, name, prefix, observed, electron))
    row["two_versions_bytes"] = sum(p.stat().st_size for p in layers.tree(prefix).values())
    parts = ("common", "first", "second", "qt")
    assert row["two_versions_bytes"] == sum(row[k]["bytes"] for k in parts if k in row)
    return row


def main(base, second, keeper, out, server):
    if not __debug__ or os.environ.get("DISPLAY") != ":890" or not server.isdecimal():
        raise RuntimeError("run via run.sh on the disposable seat")
    cmd = Path(f"/proc/{server}/cmdline").read_bytes().split(b"\0")
    assert Path(os.fsdecode(cmd[0])).name == "Xvfb" and cmd[1] == b":890"
    assert os.fsencode(out / "auth") in cmd and os.environ["XAUTHORITY"] == str(out / "auth")
    shared = layers.common(out, base, keeper)
    qt = layers.bundle_qt(out, base / "qt/desk")
    icd = layers.driver_fixture(out)
    data, electron = layers.externals(out)
    data["common_files"] = {k: p.stat().st_size for k, p in layers.tree(shared).items()}
    data["rows"] = {}
    screen = Surface()
    try:
        for name in NAMES:
            print("running", name, flush=True)
            data["rows"][name] = candidate(out, base, second, shared, qt, screen, icd, name, electron)
    finally:
        screen.conn.close()
    (out / "results.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(*(Path(arg) for arg in sys.argv[1:5]), sys.argv[5])
