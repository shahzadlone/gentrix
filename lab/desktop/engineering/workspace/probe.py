"""Private X11 journey. Actual client input and compositor contents, not controller acknowledgements."""

import argparse
import hashlib
import json
import os
import subprocess as sp
import traceback
from contextlib import ExitStack
from pathlib import Path
from select import select
from time import monotonic, sleep

from PIL import ImageChops, ImageStat
from Xlib import X, XK
from Xlib.ext import xtest

from launch import HOSTS, Scene, Session, command, present, process
from effects.replay import Host, Surface, wait_for
from guests import live
from measure import cpu_sample
from motion import gpu_ticks
from terminals.cut import workload
from trial import resources


def fixture(root):
    project = root / "Ridgeline"
    project.mkdir()

    def git(*args, data=None):
        return sp.check_output(["git", "-C", str(project), *args], input=data)

    git("init", "-q", "-b", "feat/trail-hero")
    body = b".trail-hero {\n    display: grid;\n    height: 420px;\n    padding: 2rem;\n}\n"
    sha = git("hash-object", "-w", "--stdin", data=body).decode().strip()
    git("update-index", "--add", "--cacheinfo", "100644", sha, "hero.css")
    (project / "hero.css").write_bytes(
        body.replace(b"height: 420px;", b"min-height: 100svh;\n    align-items: end;")
    )
    (project / "routes.ts").write_text(
        'export const trails = [\n  { name: "Skyline Trail", ascent: 1700 },\n  { name: "Panorama Point", ascent: 1270 }\n]\n'
    )
    (project / "skyline.html").write_text(
        '<section class="trail-hero">\n  <h1>Skyline Trail</h1>\n  <p>1,700 feet of elevation gain</p>\n</section>\n'
    )
    (project / ".build").write_bytes(workload())
    with (root / "checkpoint").open("xb") as f:
        for i in range(64):
            f.write(hashlib.shake_128(bytes([i])).digest(1024 * 1024))
    return project


def ms(t):
    return round(1000 * (monotonic() - t), 2)


def clock(pid):
    return sum(cpu_sample(pid).values()) / os.sysconf("SC_CLK_TCK")


class Run:
    def __init__(self, screen, model, out, row, proc):
        self.s = screen
        self.m = model
        self.out = out
        self.row = row
        self.proc = proc
        self.scene = Scene(model)
        self.pic = None
        self.host = Host(screen, proc)
        self.scene.measure = True

    def mark(self, name):
        self.row["phase"] = name

    def render(self, phase=None, prior=None, step=1, check=False, label=None):
        start = monotonic()
        pic = self.scene.paint(phase, prior, step)
        prepared = monotonic()
        present(self.proc, pic)
        sent = monotonic()
        if not self.host.window:
            wait_for(self.host.locate, "native stage", 25)
        token = pic.getpixel((1320, 882))

        def visible():
            actual = self.s.grab(1320, 882, 1, 1).getpixel((0, 0))
            return max(abs(l - r) for l, r in zip(actual, token)) <= 3

        wait_for(visible, "frame witness", 4)
        elapsed = ms(start)
        self.row["frames"].append(
            [
                self.row["phase"],
                round((prepared - start) * 1000, 2),
                round((sent - prepared) * 1000, 2),
                elapsed,
            ]
        )
        if check or label:
            actual = self.s.grab(0, 0, 1344, 900)
            delta = ImageChops.difference(pic, actual.convert("RGB"))
            error = max(
                max(ImageStat.Stat(delta.crop(box)).mean)
                for box in (
                    (0, 0, 252, 900),
                    (252, 0, 1344, 110),
                    (264, 110, 792, 854),
                    (792, 110, 1330, 854),
                )
            )
            self.row["checks"].append([label or self.row["phase"], round(error, 5)])
            if label and self.out:
                (self.out).mkdir(exist_ok=True)
                actual.save(self.out / (label + ".png"))
            if error > 1.5:
                raise AssertionError(f"content MAE {error:.3f}")
        self.pic = pic

    def receive(self, want):
        if not select([self.proc.stdout], [], [], 2)[0]:
            raise TimeoutError("native input: " + want)
        event = self.proc.stdout.readline().decode().strip()
        if event != want:
            raise AssertionError(f"expected {want}, got {event!r}")
        return self.m.input(event)

    def button(self, down):
        xtest.fake_input(self.s.conn, X.ButtonPress if down else X.ButtonRelease, 1)
        self.s.conn.sync()

    def click(self, x, y, hold=False):
        self.s.move(x, y)
        sleep(0.032)
        start = monotonic()
        self.button(True)
        try:
            phase = self.receive(f"click {x} {y}")
            self.row["events"].append(["press", ms(start)])
            return phase
        finally:
            if not hold:
                self.button(False)

    def key(self, key, reply):
        if not self.host.owns_focus():
            raise AssertionError("lost input focus")
        code = self.s.conn.keysym_to_keycode(XK.string_to_keysym(key))
        start = monotonic()
        xtest.fake_input(self.s.conn, X.KeyPress, code)
        xtest.fake_input(self.s.conn, X.KeyRelease, code)
        self.s.conn.sync()
        phase = self.receive(reply)
        self.row["events"].append([key, ms(start)])
        return phase

    def animate(self, phase, label):
        assert phase
        prior = self.pic
        for i in range(1, 10):
            self.render(
                phase,
                prior,
                i / 10,
                check=i == 5,
                label=f"{label}-{i}" if label in ("park", "recover") else None,
            )
        self.render(label=label)

    def move(self, x, y, held):
        self.s.move(x, y)
        v = self.host.window.query_pointer()
        assert (v.win_x, v.win_y) == (x, y)
        assert bool(v.mask & X.Button1Mask) == held
        self.m.motion(v.win_x, v.win_y, held)

    def drag(self, x, y, tx, ty, label):
        self.mark(label)
        self.click(x, y, True)
        try:
            assert self.m.drag
            for i in range(1, 11):
                self.move(x + (tx - x) * i // 10, y + (ty - y) * i // 10, True)
                self.render(
                    check=i == 6, label="snap" if i == 10 and label == "swap" else None
                )
        finally:
            self.button(False)
        self.move(tx, ty, False)
        self.render(label=label)
        self.m.trail.clear()

    def run(self):
        m = self.m
        self.mark("open")
        self.render(label="source")
        pid = self.proc.pid
        self.row["resting"] = resources(pid)
        cpu = clock(pid)
        gfx, denied = gpu_ticks(pid)
        start = monotonic()
        self.mark("matrix")
        for i in range(10):
            self.render(check=i in (4, 9))
        self.mark("inbox")
        self.animate(self.click(219, 380), "inbox")
        assert m.inbox
        self.click(177, 381)
        assert not m.inbox
        self.drag(799, 437, 919, 437, "resize")
        assert m.width == 655
        self.drag(315, 133, 1138, 354, "swap")
        assert m.slots == [1, 0]
        self.mark("type")
        t = monotonic()
        for char in "echo ridge":
            self.key(
                char if char != " " else "space",
                "space" if char == " " else "text " + char,
            )
        self.key("Return", "enter")
        m.shells.wait_for(0, "\nridge\n")
        m.refresh()
        self.render(label="typed")
        self.row["echo_ms"] = ms(t)
        assert "ridge" not in m.lines[1].lower().replace("ridgeline", "")
        self.mark("draft")
        self.key("z", "text z")
        m.shells.wait_for(0, "z")
        m.refresh()
        self.render(check=True)
        saved = m.lines[:]
        self.mark("park")
        self.animate(self.key("F8", "f8"), "park")
        assert m.parked
        self.mark("recover")
        self.animate(self.key("F9", "f9"), "recover")
        assert not m.parked and m.lines == saved
        for theme in ("Iris", "Lotus", "Source"):
            self.mark(theme)
            self.animate(self.click(128, 799), theme.lower() + "-theme")
            assert m.theme == theme and m.width == 655 and m.slots == [1, 0]
        for x, label in ((935, "Focus"), (1016, "Gather")):
            self.mark(label)
            self.animate(self.click(x, 26), label.lower())
            assert m.overlay == label
            self.click(1099, 451)
            assert m.active == 0 and m.overlay is None
            self.render(check=True)
        self.mark("files")
        self.click(1117, 26)
        assert "100svh" in m.buffer
        self.render(label="files")
        self.click(350, 228)
        assert "Panorama Point" in m.buffer
        self.render(check=True)
        self.mark("changes")
        self.click(1222, 26)
        self.click(324, 200)
        assert "-    height: 420px;" in m.buffer and "+    min-height:" in m.buffer
        self.render(label="changes")
        self.mark("topology")
        self.click(128, 76)
        self.render(label="map")
        self.click(780, 711)
        assert m.transfer.worker
        self.render(label="copy")
        self.row["progress"] = [m.transfer.percent]
        self.click(336, 77)
        assert m.overlay is None
        self.render(check=True)
        self.row["progress"].append(m.transfer.percent)
        m.transfer.worker.join(timeout=5)
        assert m.transfer.phase == "Verified"
        self.click(122, 76)
        self.render(label="verified")
        self.row["progress"].append(m.transfer.percent)
        self.row["run_ms"] = ms(start)
        self.row["cpu_s"] = round(clock(pid) - cpu, 3)
        end, excluded = gpu_ticks(pid)
        both = set(gfx) & set(end)
        self.row["gfx_ms"] = (
            round(sum(end[k] - gfx[k] for k in both) * 1e-6, 2) if both else None
        )
        self.row["unreadable"] = denied + excluded
        self.row["active"] = resources(pid)
        if m.guest:
            self.mark("gents")
            self.click(507, 76)
            self.render(label="review")
            m.side = 0
            self.key("a", "text a")
            assert m.guest.state[0]["draft"].endswith("a")
            self.render(label="draft")
            self.mark("roam")
            self.click(1090, 137)
            assert m.side == 1
            old = m.guest.state[1]["route"]
            self.key("Return", "enter")
            assert m.guest.state[1]["route"] != old
            self.render(label="roam")
            self.mark("profiles")
            self.click(671, 76)
            self.render(label="browser")
            self.click(434, 145)
            self.key("b", "text b")
            self.render(check=True)
            self.click(929, 145)
            self.key("c", "text c")
            self.render(label="profiles")
            assert [state["draft"] for state in m.guest.state] == ["b", "c"]
            self.mark("return")
            self.click(521, 76)
            self.render(check=True)
            assert m.guest.state[0]["draft"].endswith("a")
        self.mark("reconnect")
        self.click(335, 78)
        self.render(check=True)
        assert m.park(True) == "park"
        self.render(check=True)


def exercise(root, release, keeper, screen, log, guest, project, name, images, row):
    path = root / name
    path.mkdir(mode=0o700)
    os.link(root / "checkpoint", path / "checkpoint")
    if guest:
        guest.reset()
    with ExitStack() as scope:
        m = Session(path, keeper, project, guest)
        scope.callback(m.shells.request, "stop")
        scope.callback(m.close)
        argv = command(name, release)
        m.shells.request(
            "send",
            0,
            data=b"clear; echo 'Ridgeline  /  workspace'; echo; git status --short; echo; git diff --stat; echo; echo 'Review the mobile hero in Changes.'\r",
        )
        m.shells.request("send", 1, data=b"cat .build\r")
        m.shells.wait_for(0, "Review the mobile hero in Changes.\n")
        m.shells.wait_for(1, "GENTRIX CUT OK")
        m.refresh()
        with process(argv, log) as proc:
            run = Run(screen, m, images, row, proc)
            run.run()
        m.close()
        row["phase"] = "reopen"
        with process(argv, log) as proc:
            r = Session(path, keeper)
            scope.callback(r.close)
            assert r.parked and r.slots == [1, 0] and r.width == 655
            run = Run(screen, r, images, row, proc)
            run.render(check=True)
            run.key("F9", "f9")
            run.render(label="reattached")
            assert (
                r.shells.epoch == m.shells.epoch and r.lines == m.lines and not r.parked
            )
            run.key("BackSpace", "backspace")
            r.shells.wait_for(0, "ridge")
            r.refresh()
            run.render(check=True)
        row["phase"] = "complete"


def main(args):
    if os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"] or os.environ[
        "DISPLAY"
    ] not in {":754", ":842"}:
        raise ValueError("private display only")
    out = args.out
    project = fixture(out)
    results = {}
    screen = Surface()
    with (out / "private.log").open("w") as log, ExitStack() as scope:
        guest = (
            live.Live(scope.enter_context(process(live.command(), log)))
            if args.guests
            else None
        )
        for name in args.names or HOSTS:
            if name not in HOSTS:
                raise ValueError(name)
            if name == "floem" and not args.stock:
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            else:
                os.environ.pop("FLOEM_FORCE_TINY_SKIA", None)
            row = results[name] = {
                "phase": "setup",
                "frames": [],
                "events": [],
                "checks": [],
            }
            try:
                exercise(
                    out,
                    args.release,
                    args.keeper,
                    screen,
                    log,
                    guest,
                    project,
                    name,
                    out / "pictures" if name == args.pictures else None,
                    row,
                )
            except (
                AssertionError,
                RuntimeError,
                OSError,
                ValueError,
                sp.SubprocessError,
            ) as e:
                traceback.print_exc(file=log)
                log.flush()
                row["error"] = type(e).__name__
                print(name, repr(e), flush=True)
                screen.grab(0, 0, 1344, 900).save(out / (name + "-failure.png"))
            print(
                name,
                row["phase"],
                len(row["frames"]),
                row.get("run_ms"),
                row.get("gfx_ms"),
                flush=True,
            )
            (out / "results.json").write_text(
                json.dumps(results, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("out", "release", "keeper"):
        p.add_argument(k, type=Path)
    p.add_argument("names", nargs="*")
    p.add_argument("--pictures", default="quick")
    p.add_argument("--guests", action="store_true")
    p.add_argument("--stock", action="store_true")
    main(p.parse_args())
