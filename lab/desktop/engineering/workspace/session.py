"""The desktop owns views. Only the keeper owns PTYs. This is a local engineering session."""

import hashlib
import json
import os
import sqlite3
import subprocess as sp
import sys
from collections import deque
from pathlib import Path
from threading import Thread

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from shells import Shells

THEMES = ("Source", "Iris", "Lotus")
TOOLS = {
    "Terminal": ("Shell", "Build log"),
    "Review": ("Gents", "Pi Roam"),
    "Browser": ("Blue profile", "Gold profile"),
}
GUESTS = {"Review": ["gents", "roam"], "Browser": ["blue", "gold"]}
KEYS = {
    "enter": b"\r",
    "backspace": b"\x7f",
    "space": b" ",
    "tab": b"\t",
    "left": b"\x1b[D",
    "right": b"\x1b[C",
}


def file_list(path):
    return sorted(
        (
            f.name
            for f in path.iterdir()
            if not f.name.startswith(".") and not f.is_symlink() and f.is_file()
        )
    )[:18]


def git(path, *args):
    proc = sp.run(
        ["git", "-C", str(path), *args],
        capture_output=True,
        timeout=5,
        env={
            "PATH": os.defpath,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        },
    )
    return (
        proc.stdout.decode(errors="replace")
        if proc.returncode == 0
        else "No Git worktree available."
    )


class Checkpoint:
    """A real byte-transfer rehearsal of sealed sample data, not live Bay migration."""

    def __init__(self, folder):
        self.folder = folder
        self.bytes = 0
        self.total = 0
        self.phase = "Ready"
        self.worker = None

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        self.phase = "Checking"
        self.bytes = 0
        self.worker = Thread(target=self.copy)
        self.worker.start()

    def copy(self):
        source = self.folder / "checkpoint"
        dest = self.folder / "receiver.tmp"
        try:
            self.total = source.stat().st_size
            digest = hashlib.sha256()
            self.phase = "Copying"
            with source.open("rb") as src, dest.open("wb") as out:
                while chunk := src.read(256 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
                    self.bytes += len(chunk)
                out.flush()
                os.fsync(out.fileno())
            self.phase = "Verifying"
            with dest.open("rb") as remote:
                if (
                    hashlib.file_digest(remote, "sha256").digest() != digest.digest()
                    or self.total != self.bytes
                ):
                    self.phase = "Mismatch"
                    return
            dest.replace(self.folder / "verified")
            self.phase = "Verified"
        except OSError:
            self.phase = "Failed"

    @property
    def percent(self):
        return int(self.bytes * 100 / max(1, self.total))


class Session:
    def __init__(self, root, keeper, project=None, guest=None):
        self.root = root
        self.guest = guest
        self.db = sqlite3.connect(root / "layout.sqlite")
        self.db.execute(
            "create table if not exists view (id integer primary key, data text not null)"
        )
        row = self.db.execute("select data from view where id=1").fetchone()
        self.project = Path(project).resolve() if project else None
        self.theme = "Source"
        self.slots = [0, 1]
        self.active = 0
        self.width = 535
        self.parked = False
        self.inbox = False
        if row:
            state = json.loads(row[0])
            self.project = Path(state.pop("project"))
            self.shells = Shells(root / "owner", keeper, state.pop("epoch"))
            self.__dict__.update(state)
            self.reconcile()
        else:
            if not self.project or not self.project.is_dir():
                raise ValueError("Pass --project to create a workspace")
            self.shells = Shells.start(root / "owner", keeper, 2, self.project)
            self.save()
        self.view = "Terminal"
        self.overlay = None
        self.drag = None
        self.trail = deque(maxlen=7)
        self.highlight = None
        self.split_guest = 560
        self.side = 0
        self.loaded = None
        self.transfer = Checkpoint(root) if (root / "checkpoint").is_file() else None
        self.files = file_list(self.project)
        self.file = self.files[0] if self.files else None
        self.buffer = ""
        self.branch = git(self.project, "branch", "--show-current").strip()
        self.lines = ["", ""]
        self.closed = set()
        self.resize()
        self.refresh()

    def reconcile(self):
        # Crash midway through a two-PTY operation: never expose input to
        # just one half or silently unpark the half that lost its writer.
        records = self.shells.request("list").splitlines()[2:]
        states = [row.split()[2] for row in records]
        if len(states) != 2:
            raise ValueError("this workspace requires exactly two PTYs")
        if self.parked or "parked" in states:
            for i, state in enumerate(states):
                if state == "live":
                    self.shells.request("park", i)
            self.parked = True
            self.save()

    def save(self):
        with self.db:
            self.db.execute(
                "insert or replace into view values (1,?)",
                (
                    json.dumps(
                        dict(
                            epoch=self.shells.epoch,
                            project=str(self.project),
                            theme=self.theme,
                            slots=self.slots,
                            active=self.active,
                            width=self.width,
                            parked=self.parked,
                            inbox=self.inbox,
                        )
                    ),
                ),
            )

    def close(self):
        self.db.close()
        if self.transfer and self.transfer.worker:
            self.transfer.worker.join()

    def exited(self):
        return {
            int(r.split()[0])
            for r in self.shells.request("list").splitlines()[2:]
            if r.split()[2] == "closed"
        }

    def refresh(self):
        if self.parked:
            return False
        finished = self.exited()
        changed = self.closed != finished
        for i in (0, 1):
            if i in self.closed and self.lines[i]:
                continue
            lines = self.shells.request("capture", i)
            changed |= self.lines[i] != lines
            self.lines[i] = lines
        self.closed = finished
        return changed

    def resize(self):
        if self.parked:
            return
        finished = self.exited()
        for i, w in zip(self.slots, (self.width, 1070 - self.width)):
            if i not in finished:
                self.shells.request("resize", i, (w - 42) // 8, 29)

    def document(self, name):
        if name not in self.files:
            raise ValueError(name)
        self.file = name
        path = self.project / name
        if self.overlay == "Changes":
            self.buffer = (
                git(self.project, "diff", "--no-textconv", "--no-ext-diff", "--", name)
                or "No unstaged changes."
            )
        else:
            try:
                with open(
                    os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
                ) as f:
                    self.buffer = f.read(12000).decode(errors="replace")
            except OSError:
                self.buffer = "Cannot read this file."

    def tool(self, name):
        self.overlay = None
        if name in GUESTS and self.guest and self.loaded != name:
            self.guest.show(GUESTS[name], self.split_guest)
            self.loaded = name
        self.view = name

    def motion(self, x, y, held):
        if self.trail and self.trail[-1] == (x, y) and held:
            return
        self.trail.append((x, y))
        if self.drag == "resize":
            self.width = min(706, max(364, x - 264))
            if abs(self.width - 535) <= 14:
                self.width = 535
            if not held:
                self.resize()
        if self.drag == "swap":
            self.highlight = (
                int(x > 264 + self.width) if 270 < x < 1330 and 108 < y < 852 else None
            )
            if (
                not held
                and self.highlight is not None
                and self.highlight != self.slots.index(self.active)
            ):
                self.slots.reverse()
                self.resize()
        if not held:
            if self.drag:
                self.save()
            self.drag = self.highlight = None

    def park(self, hide):
        if self.parked == hide or self.view != "Terminal":
            return
        # Before revocation or restoration, persist a fail-closed intent. A
        # new desktop reconciles this with the keeper even after a hard kill.
        self.parked = True
        self.save()
        for i, r in enumerate(self.shells.request("list").splitlines()[2:]):
            if r.split()[2] != "closed":
                self.shells.request("park" if hide else "resume", i)
        if not hide:
            self.parked = False
            self.save()
        self.overlay = None
        if not hide:
            self.resize()
            self.refresh()
        return "park" if hide else "recover"

    def input(self, event):
        if event.startswith("click "):
            x, y = map(int, event.split()[1:])
            return self.click(x, y)
        if self.overlay:
            return
        if event in ("f8", "f9"):
            return self.park(event == "f8")
        if self.view in GUESTS:
            if event in ("enter", "backspace", "space") or event.startswith("text "):
                self.guest.key(self.side, event.removeprefix("text "))
        elif self.view == "Terminal" and not self.parked:
            data = event[5:].encode() if event.startswith("text ") else KEYS.get(event)
            if data and self.active not in self.closed:
                try:
                    self.shells.request("send", self.active, data=data)
                except sp.CalledProcessError:
                    # The foreground shell can have exited since the last frame.
                    self.refresh()
                    if self.active not in self.closed:
                        raise

    def click(self, x, y):
        if x < 252:
            if 60 <= y <= 98:
                self.overlay = "Machines" if self.overlay != "Machines" else None
                return "layers"
            if 164 < y < 212:
                self.tool("Terminal")
                return
            if 360 <= y <= 402 and x > 149:
                self.inbox = x >= 201
                self.save()
                return "layers"
            if self.guest:
                for side, center in enumerate((547, 457) if self.inbox else (435, 511)):
                    if abs(y - center) <= 24:
                        self.side = side
                        self.tool("Review")
                        return
            if 780 <= y <= 821:
                self.theme = THEMES[(THEMES.index(self.theme) + 1) % len(THEMES)]
                self.save()
                return "theme"
            if y >= 825:
                self.tool("Terminal")
                return self.park(not self.parked)
            return
        if y < 54:
            for start, end, layer in (
                (889, 972, "Focus"),
                (978, 1076, "Gather"),
                (1082, 1170, "Files"),
                (1176, 1330, "Changes"),
            ):
                if start <= x <= end:
                    self.overlay = None if self.overlay == layer else layer
                    if self.overlay in ("Files", "Changes") and self.file:
                        self.document(self.file)
                    return "layers"
            return
        if y < 102:
            for idx, name in enumerate(TOOLS):
                if 267 + idx * 175 <= x < 435 + idx * 175 and (idx == 0 or self.guest):
                    self.tool(name)
                    return
            if 1154 <= x < 1328 and 62 <= y < 95:
                return "leave"
            return
        if self.overlay:
            if (
                self.overlay in ("Files", "Changes")
                and 270 < x < 545
                and 186 <= y < 186 + 32 * len(self.files)
            ):
                self.document(self.files[(y - 186) // 32])
            elif (
                self.overlay == "Machines"
                and self.transfer
                and 606 < x < 991
                and 688 < y < 750
            ):
                self.transfer.start()
            elif self.overlay in ("Focus", "Gather") and x > 270 and not self.parked:
                self.active = self.slots[int(x >= 800)]
                self.tool("Terminal")
                self.save()
                return "layers"
            return
        if self.view in GUESTS:
            self.side = int(x >= 798)
            ox = 270 if self.side == 0 else 808
            if ox <= x < ox + 518 and 216 <= y < 630:
                self.guest.click(
                    self.side, (x - ox) * 560 // 518, (y - 216) * 448 // 414
                )
        elif not self.parked and 110 <= y < 855:
            if abs(x - (264 + self.width)) < 9:
                self.drag = "resize"
            else:
                self.active = self.slots[int(x > 264 + self.width)]
                self.save()
                if y < 159:
                    self.drag = "swap"
