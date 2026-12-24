"""Host controller for the native workspace experiments, not a window manager."""

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from select import select
from subprocess import PIPE, Popen, check_output
from textwrap import wrap
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageStat
from presenter import Viewer
from run import wait_for
from trial import BLUE, MINT, elapsed
from wire import encode
from Xlib import XK, X
from Xlib.error import BadDrawable, BadWindow
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
SESSIONS = json.loads((HERE.parent / "wide/gents/sessions.json").read_text())


def command(app, root):
    folder = root / app
    if app in ("gtk", "tk"):
        return [sys.executable, str(folder / "desk.py")]
    if app == "electron":
        return [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            "--force-renderer-accessibility",
            str(folder / "electron/main.cjs"),
        ]
    if app == "swing":
        return ["java", "-jar", str(folder / "desk.jar")]
    argv = [str(folder / "desk")]
    if app == "imgui":
        argv += [
            check_output(["fc-match", face, "-f", "%{file}"], text=True)
            for face in ("DejaVu Sans", "DejaVu Sans:style=Bold", "DejaVu Sans Mono")
        ]
    return argv


@contextmanager
def process(argv, log):
    with Popen(
        argv, stdin=PIPE, stdout=PIPE, stderr=log, cwd=os.environ["HOME"]
    ) as proc:
        try:
            yield proc
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=8)
            finally:
                if proc.poll() is None:
                    proc.kill()
        if proc.returncode:
            raise RuntimeError(f"{Path(argv[0]).name}: exit {proc.returncode}")


class Host(Viewer):
    # Use the existing focus-proxy interlock; the surface size and wire protocol differ.
    def __init__(self, screen, proc):
        self.screen, self.proc = screen, proc
        self.x = 0
        self.window = None
        self.pulse = False

    def locate(self):
        if self.proc.poll() is not None:
            raise RuntimeError(f"workspace exited {self.proc.returncode}")
        for window in reversed(self.screen.root.query_tree().children):
            try:
                g = window.get_geometry()
                if window.get_attributes().map_state != X.IsViewable:
                    continue
                # Chromium deliberately shrinks a screen-sized, non-fullscreen
                # window on unmanaged X11. Apply the missing WM configure.
                if (g.width, g.height) == (1343, 899):
                    window.configure(width=1344, height=900)
                    self.screen.conn.sync()
                    continue
                if (g.width, g.height) == (1344, 900):
                    self.window = window
                    self.focus()
                    return True
            except (BadDrawable, BadWindow):
                continue
        return False

    def paint(self, fields, pixels):
        self.pulse = not self.pulse
        frame = encode([str(int(self.pulse)), *fields], *pixels)
        self.proc.stdin.write(frame)
        self.proc.stdin.flush()
        if self.window is None:
            wait_for(self.locate, "native workspace window", 25)
        target = MINT if self.pulse else BLUE

        def visible():
            pixel = self.screen.grab(1315, 27, 1, 1).getpixel((0, 0))
            return max(abs(a - b) for a, b in zip(pixel, target)) <= 5

        try:
            wait_for(visible, f"frame {target}", 12)
        except TimeoutError:
            print(
                "stalled",
                fields[:3],
                self.screen.grab(1315, 27, 1, 1).getpixel((0, 0)),
                flush=True,
            )
            raise
        return len(frame)

    def press(self, key):
        assert self.owns_focus(), "wrong input recipient"
        conn = self.screen.conn
        code = conn.keysym_to_keycode(XK.string_to_keysym(key))
        assert code
        xtest.fake_input(conn, X.KeyPress, code)
        conn.flush()
        sleep(0.020)
        xtest.fake_input(conn, X.KeyRelease, code)
        conn.sync()
        if not select([self.proc.stdout], [], [], 4)[0]:
            raise TimeoutError(f"no reply for {key}")
        received = self.proc.stdout.readline().decode().strip()
        expected = {"Return": "enter", "BackSpace": "backspace"}.get(key, key.lower())
        if received != expected:
            raise ValueError((received, expected))
        return received


class Guests:
    def __init__(self, proc):
        self.proc = proc
        self.pids = [None, None]
        self.pixels = [b"", b""]

    def images(self, request):
        self.proc.stdin.write((json.dumps(request) + "\n").encode())
        self.proc.stdin.flush()
        if not select([self.proc.stdout], [], [], 25)[0]:
            raise TimeoutError("guest was not ready")
        reply = self.proc.stdout.readline()
        if not reply:
            raise RuntimeError("guest controller exited")
        for item, response in zip(request, json.loads(reply), strict=True):
            assert response["bytes"] == item["width"] * 448 * 4
            data = self.proc.stdout.read(response["bytes"])
            yield (
                response,
                Image.frombytes(
                    "RGBA", (item["width"], 448), data, "raw", "BGRA"
                ).tobytes(),
            )

    @contextmanager
    def roam(self, split):
        ((response, pixels),) = self.images([{"index": 2, "width": 1120 - split}])
        assert (
            response["route"] == "/stand-in/next?view=two"
            and response["pid"] not in self.pids
        )
        old = self.pixels[1]
        self.pixels[1] = pixels
        try:
            yield
        finally:
            self.pixels[1] = old
            self.proc.stdin.write(b'"unmount"\n')
            self.proc.stdin.flush()
            if not select([self.proc.stdout], [], [], 6)[0]:
                raise TimeoutError("Pi bridge did not release its view")
            assert self.proc.stdout.readline() == b"closed\n"

    def park(self, parked):
        self.proc.stdin.write(b'"park"\n' if parked else b'"recover"\n')
        self.proc.stdin.flush()
        if not select([self.proc.stdout], [], [], 6)[0]:
            raise TimeoutError("guest input handoff")
        assert self.proc.stdout.readline() == b"done\n"

    def update(self, indices, split, drafts, *, key=None, crash=False):
        request = [
            {
                "index": i,
                "width": (split, 1120 - split)[i],
                "initial": drafts[i],
                "key": key,
                "crash": crash,
            }
            for i in indices
        ]
        for i, (response, pixels) in zip(indices, self.images(request), strict=True):
            assert response["draft"] == drafts[i] + (key or ""), (
                "wrong draft in returned renderer"
            )
            if crash:
                assert response["pid"] != self.pids[i]
            self.pids[i] = response["pid"]
            assert self.pids[0] != self.pids[1]
            drafts[i] = response["draft"]
            self.pixels[i] = pixels

    def compare(self, screen, split):
        errors = []
        for i, x, w in [(0, 224, split), (1, 224 + split, 1120 - split)]:
            reference = Image.frombytes("RGBA", (w, 448), self.pixels[i]).convert("RGB")
            actual = screen.grab(x, 60, w, 448)
            # Ignore the toolkit's border, but compare all interior pixels, including text.
            diff = ImageChops.difference(reference, actual).crop((5, 5, w - 5, 443))
            errors.append(round(sum(ImageStat.Stat(diff).mean) / 3, 3))
        return errors


def pane(index, width, draft, active):
    title, prompt, response = SESSIONS[index]
    columns = (width - 54) // 9
    rows = [
        "You",
        *wrap(prompt, columns),
        "",
        "Gents",
        *wrap(response.replace("**", ""), columns),
    ]
    assert len(rows) <= 9
    return [
        f"Gents   /   {title}" + ("    ·    Editing" if active else ""),
        *rows,
        *([""] * (9 - len(rows))),
        "Draft    " + (draft or "Write a reply…"),
    ]


class Workspace:
    def __init__(self, host, jobs, history):
        self.host = host
        self.jobs = jobs
        self.history = history
        self.active = 0
        self.agent = 0
        self.terminal = 0
        self.split = 560
        self.drafts = ["", ""]
        self.guests = None
        self.parked = False
        self.scroll = None
        self.prompts = [""] * len(jobs)

    def draw(self):
        views = ["Vim   /   trails.py", "Codex   /   review " + str(self.agent + 1)]
        job = self.jobs[self.agent]
        if self.parked:
            content = ["Parked", "F8    Recover both sessions"] + [""] * 20
            title = "Workspace parked"
            rows = [""] * 14
        else:
            content = []
            for i, w in enumerate((self.split, 1120 - self.split)):
                # Do not expose a hidden structured transcript under an image.
                content += (
                    [""] * 11
                    if self.guests
                    else pane(i, w, self.drafts[i], self.active == i)
                )
            title = views[self.terminal]
            text = job.output[self.terminal]
            if self.scroll is not None:
                title = f"History   /   row {self.scroll:,}"
                text = self.history.read(self.scroll)
            rows = [line.expandtabs().rstrip()[:114] for line in text.split("\n")]
            assert len(rows) == 12
            rows += ["", ""]
        status = (
            "Parked"
            if self.parked
            else ("Isolated" if self.guests else "Structured")
            + "   /   "
            + ["Ridgeline", "Review", "Vim", "Codex"][self.active]
        )
        labels = [
            ("> " if i == self.agent else "  ")
            + f"Codex {i + 1}   "
            + ("Draft" if self.prompts[i] else "Ready")
            for i in range(4)
        ]
        fields = [
            str(self.split),
            "Laptop    /    Ridgeline",
            status,
            *labels,
            *content,
            title,
            *rows,
        ]
        return self.host.paint(
            fields,
            self.guests.pixels if self.guests and not self.parked else (b"", b""),
        )

    def resize(self, width):
        self.split = max(432, min(688, width))
        if self.guests:
            self.guests.update([0, 1], self.split, self.drafts)
        return self.draw()

    def press(self, key):
        start = monotonic()
        action = self.host.press(key)
        if action == "f8":
            self.parked = not self.parked
            self.guests.park(self.parked)
        elif self.parked:
            return elapsed(start)
        elif action in ("1", "2", "3", "4"):
            self.scroll = None
            self.active = int(action) - 1
            if self.active >= 2:
                self.terminal = self.active - 2
        elif action in ("left", "right"):
            self.resize(self.split + (64 if action == "right" else -64))
            return elapsed(start)
        elif action in ("up", "down"):
            self.agent = (self.agent + (1 if action == "down" else -1)) % len(self.jobs)
            self.active = 3
            self.terminal = 1
            self.scroll = None
        elif len(action) == 1 and action.isalpha():
            if self.active < 2:
                if self.guests:
                    self.guests.update(
                        [self.active], self.split, self.drafts, key=action
                    )
                else:
                    self.drafts[self.active] += action
            else:
                desk = self.jobs[self.agent]
                before = [d.output.copy() for d in self.jobs]
                desk.write(self.terminal, action)
                if self.terminal:
                    self.prompts[self.agent] += action
                    wait_for(
                        lambda: (
                            desk.output[1] != before[self.agent][1]
                            and self.prompts[self.agent] in desk.output[1]
                        ),
                        "Codex draft",
                    )
                else:
                    wait_for(
                        lambda: desk.output[0] != before[self.agent][0], "Vim input"
                    )
                assert all(
                    old[p] == d.output[p]
                    for old, d in zip(before, self.jobs)
                    for p in (0, 1)
                    if d != desk or p != self.terminal
                ), "sibling input changed"
        else:
            raise ValueError(action)
        self.draw()
        return elapsed(start)
