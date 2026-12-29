"""Native XTest input and XGetImage evidence, independent of any runtime build."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import socket
from stat import S_IMODE
import subprocess as sp
import sys
from time import sleep

from Xlib import X

from guest import brief

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from desktop import Window, seat, wait_for


@contextmanager
def running(command, **kwargs):
    child = sp.Popen(command, **kwargs)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=4)


@contextmanager
def reader(trace):
    # Pass neither display credentials nor an inherited desktop connection.
    with trace.open("wb") as log, running(
        [sys.executable, "-I", HERE / "guest.py", "--trace"], env={}, stdout=log
    ) as child:
        yield child


def exchanges(trace):
    lines = trace.read_bytes().splitlines(keepends=True)
    assert lines and len(lines) % 2 == 0
    events = []
    for request, response in zip(lines[::2], lines[1::2], strict=True):
        route, card = json.loads(request), json.loads(response)
        assert set(route) == {
            "type", "generation", "revision", "width", "height", "focused",
            "km", "depart", "rest", "pace",
        }
        assert card["revision"] == route["revision"] and card["generation"] == route["generation"]
        events.append(route)
    return events, lines[1]


class Study(Window):
    def report(self, win):
        if self.app.poll() is not None:
            raise RuntimeError(f"field desk exited: {self.app.returncode}")
        prop = win.get_property(self.title, X.AnyPropertyType, 0, 4096)
        if prop and prop.value.startswith(b"Pane {"):
            return json.loads(prop.value.removeprefix(b"Pane "))

    def state(self, **fields):
        def matched():
            state = self.report(self.win)
            if state and all(state[k] == v for k, v in fields.items()):
                return state

        try:
            return wait_for(matched, str(fields))
        except TimeoutError:
            print("last observed:", self.report(self.win), file=sys.stderr)
            raise

    def shot(self, name, caption):
        # The title property can precede the backing store flush by a paint cycle.
        sleep(0.08)
        self.capture("coop-" + name, caption)

    def resize(self, width, height):
        self.win.configure(width=width, height=height)
        self.conn.sync()

    def exercise(self):
        first = self.state(focus="pace", connected=False, editor=True, name="Meeting note")
        assert S_IMODE(Path.cwd().stat().st_mode) == 0o700
        mode = S_IMODE(Path("reader.sock").stat().st_mode)
        assert mode & 0o077 == 0
        note = "Meet at the south jetty"
        selection = dict(start=12, end=17, cursor=17, draft=note, focused=True)
        with reader(Path("one.log")) as old:
            wide = self.state(generation=1, arrival="11:15", hint="Following the walking pace")
            assert wide["width"] >= 500 and "before you reach the lake" in wide["detail"]
            # No takeover of a live attachment, even by another same-user client.
            with socket.socket(socket.AF_UNIX) as extra:
                extra.settimeout(3)
                extra.connect("reader.sock")
                assert extra.recv(1) == b""
            self.key("Control_L+2")
            self.type(note)
            self.state(focus="note", draft=note, focused=True, hint="Editing the meeting note")
            self.shot("draft", "A display-free route reader computes the arrival. The Qt host keeps the meeting note.")
            self.key("Control_L+1")
            self.state(focus="pace", arrival="11:15", hint="Following the walking pace")
            self.key("Up")
            self.state(focus="pace", pace=21, draft=note, focused=False, arrival="11:24",
                       hint="Following the walking pace")
            self.resize(920, 580)
            small = self.state(arrival="11:24", detail="3 h 09 min walking + 15 min rest")
            assert small["width"] < 500 and small["height"] < wide["height"]
            self.shot("compact", "Ctrl+1 returns to pace. The smaller pane gets a shorter calculation and a new arrival time.")
            self.key("Control_L+2")
            self.key("Home")
            for _ in range(3):
                self.key("Control_L+Right")
            for _ in range(5):
                self.key("Shift_L+Right")
            self.state(**selection, arrival="11:24", hint="Editing the meeting note")
            old.kill()
            assert old.wait(timeout=4) == -signal.SIGKILL
            down = self.state(connected=False, **selection)
            assert "disconnected" in down["detail"] and down["arrival"] != "11:24"
        original, replay = exchanges(Path("one.log"))
        assert original[0]["revision"] == 1 and not original[0]["focused"]
        assert any(e["focused"] and e["width"] == wide["width"] for e in original)
        assert original[-1]["focused"] and original[-1]["width"] == small["width"]
        assert original[-1]["height"] == small["height"] and original[-1]["pace"] == 21

        changed = note.replace("south", "north")
        self.type("north")
        self.state(draft=changed, cursor=17)
        self.key("Control_L+z")
        self.state(draft=note)
        self.key("Control_L+Shift_L+z")
        self.state(draft=changed)
        self.key("Control_L+1")
        self.key("Up")
        self.key("Up")
        self.key("Control_L+2")
        self.key("End")
        retained = dict(draft=changed, pace=23, cursor=len(changed), focused=True)
        self.state(connected=False, **retained)
        self.shot("offline", "After SIGKILL the estimate disappears. Editing, undo and redo still work, as does changing the plan.")

        # Replay a real old card on a new connection with the same revision number.
        with socket.socket(socket.AF_UNIX) as replay_peer:
            replay_peer.settimeout(3)
            replay_peer.connect("reader.sock")
            with replay_peer.makefile("rb") as stream:
                current = json.loads(stream.readline())
                assert current["generation"] == 2 and current["revision"] == 1
                replay_peer.sendall(replay)
                pending = dict(accepted=0, arrival="— : —", detail="", **retained)
                self.state(wrong_generation=1, **pending)
                self.resize(1160, 630)
                newer = json.loads(stream.readline())
                assert newer["revision"] > current["revision"]
                replay_peer.sendall(json.dumps(brief(current)).encode() + b"\n")
                self.state(wrong_revision=down["wrong_revision"] + 1, **pending)
                # Even a current card cannot change the draft: close on an unknown field.
                bad = dict(brief(newer), draft="overwrite")
                replay_peer.sendall(json.dumps(bad).encode() + b"\n")
                assert stream.read(1) == b""
                rejected = self.state(connected=False, invalid=1, accepted=0, **retained)

        with reader(Path("two.log")) as fresh:
            restored = self.state(generation=3, arrival="11:42", hint="Editing the meeting note", **retained)
            assert old.pid != fresh.pid and restored["width"] == wide["width"]
            assert restored["height"] == wide["height"] and restored["editor"]
            self.type(" at 11:42")
            self.state(draft=changed + " at 11:42", focused=True, cursor=len(changed) + 9)
            self.shot("restored", "A fresh reader uses the revised pace. Typing resumes at the same cursor in the same local note.")
        final, _ = exchanges(Path("two.log"))
        assert final[0]["pace"] == 23 and final[0]["focused"] and final[0]["generation"] == 3
        return dict(
            qt=first["qt"], input="XTest / private Xvfb", socket_mode=oct(mode),
            pane_px=[[v["width"], v["height"]] for v in (wide, small, restored)],
            arrivals=[v["arrival"] for v in (wide, small, restored)],
            generations=[wide["generation"], rejected["generation"], restored["generation"]],
            rejected={k: rejected[k] for k in ("wrong_generation", "wrong_revision", "invalid")},
            concurrent_peer_refused=True, draft_on_wire=False, guest_exit="SIGKILL",
            accessible_editor=first["name"], selection_after_kill=[down["start"], down["end"]],
            offline_undo_redo=True, cursor_after_reconnect=restored["cursor"], shots=self.shots,
        )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("evidence requires assertions")
    out = Path(sys.argv[1])
    with seat(Path.cwd()) as (display, connection):
        env = dict(os.environ, DISPLAY=display, QT_QPA_PLATFORM="xcb", QT_SCALE_FACTOR="1",
                   DBUS_SESSION_BUS_ADDRESS="disabled:", LIBGL_ALWAYS_SOFTWARE="1",
                   GENTRIX_DESKTOP_OBSERVE="1")
        with running(["./desk"], env=env) as host:
            result = Study(host, connection, out / "images").exercise()
    (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")
