"""Switch the terminal paint path in a live workspace. Use only the private X11 seat."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from time import monotonic
import traceback

from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "workspace"))
from probe import (
    HOSTS,
    Run,
    Scene,
    Session,
    Surface,
    clock,
    command,
    fixture,
    live,
    ms,
    process,
    resources,
)


class Layered(Scene):
    """Keep at most one clean surface per PTY, never a snapshot of an overlay."""

    def __init__(self, model):
        super().__init__(model)
        self.measure = True
        self.preview = 0
        self.reduced = False
        self.cache = {}
        self.hits = self.misses = 0

    def terminal(self, x, y, w, h, i, readonly=False):
        m = self.m
        key = (m.theme, w, h, m.lines[i], m.active == i, i in m.closed, readonly)
        previous = self.cache.get(i)
        if previous and previous[0] == key:
            self.hits += 1
            self.im.paste(previous[1], (x, y), previous[2])
            return
        self.misses += 1
        super().terminal(x, y, w, h, i, readonly)
        # Leave Matrix moving through the corners even when the pane is idle.
        mask = Image.new("1", (w, h))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=11, fill=1)
        self.cache[i] = (key, self.im.crop((x, y, x + w, y + h)), mask)

    def paint(self, transition=None, prior=None, step=1):
        return super().paint(transition, prior, step, self.reduced)

    def view(self):
        super().view()
        if not self.preview:
            return
        x, y = 251 + round(20 * self.preview), 245
        self.box(x, y, 360, 338, self.panel, 14, self.edge)
        self.icon("gents", x + 15, y + 23, 21)
        self.t(x + 47, y + 23, "Trail review", b=650)
        self.t(x + 340, y + 23, "Preview only", self.accent, 12, align="r")
        thumb = Image.frombytes("RGBA", (560, 448), self.m.guest.pixels[0]).resize(
            (330, 264), Image.Resampling.LANCZOS
        )
        self.im.paste(thumb, (x + 15, y + 46))
        self.mono(x + 16, y + 323, "Ridgeline  /  Review  /  Gents", n=11)


class Journey(Run):
    def shot(self, label=None):
        self.render(check=True, label=label)
        return self.pic

    def equivalent(self, label):
        # Same phase, model and frame clock; include glyphs, focus, map and cursor.
        ref = Scene(self.m)
        ref.measure = True
        ref.frame = self.scene.frame
        expected = ref.paint(reduced=self.scene.reduced)
        image = self.shot(label)
        diff = ImageChops.difference(image, expected).getbbox()
        assert diff is None, (label, diff)
        self.row["equivalent"].append(label)

    def change(self, side, next_key):
        guest = self.m.guest
        target, other = guest.state[side], guest.state[1 - side]
        old = target["lease"]
        t = monotonic()
        guest.crash(side)
        assert target["pid"] != guest.state[side]["pid"]
        assert other == guest.state[1 - side]
        for field in ("draft", "revision", "path"):
            assert target.get(field) == guest.state[side].get(field)
        guest.key(side, "x", old)
        assert (
            guest.info["denied"] == "stale"
            and guest.state[side]["draft"] == target["draft"]
        )
        self.shot()
        self.row["crash_ms"].append(ms(t))
        assert self.m.side == side
        self.key(next_key, "text " + next_key)
        assert guest.state[side]["draft"] == target["draft"] + next_key

    def run(self):
        m = self.m
        row = self.row
        self.mark("Source")
        self.shot("source")
        row["rest"] = resources(self.proc.pid)
        cpu = clock(self.proc.pid)
        start = monotonic()
        self.mark("full")
        old = self.pic
        for _ in range(6):
            self.shot()
        crop = (0, 310, 245, 346)
        assert ImageChops.difference(old.crop(crop), self.pic.crop(crop)).getbbox()
        # Replace just the pane painter. Do not restart the client or reattach the shell.
        clock_frame = self.scene.frame
        self.scene = Layered(m)
        self.scene.frame = clock_frame
        self.mark("cached")
        self.equivalent("install")
        for _ in range(6):
            self.shot()
        self.mark("keyboard")
        self.key("z", "text z")
        m.shells.wait_for(0, "lab $ z")
        m.refresh()
        self.equivalent("editing")
        self.mark("preview")
        guest = m.guest
        guest.show(["gents", "roam"])
        m.loaded = "Review"
        original = m.lines.copy()
        self.move(108, 435, False)
        for i in range(1, 6):
            self.scene.preview = i / 5
            self.shot("peek" if i == 5 else None)
        # The native key must still belong to the shell under a hover preview.
        self.key("a", "text a")
        m.shells.wait_for(0, "lab $ za")
        m.refresh()
        assert guest.state[0]["draft"] == "" and m.lines[1] == original[1]
        self.scene.preview = 0
        self.move(400, 400, False)
        m.trail.clear()
        self.equivalent("leave-preview")
        self.mark("inbox")
        self.click(218, 380)
        assert m.inbox
        self.shot("inbox")
        self.click(103, 457)
        assert m.view == "Review" and m.side == 1
        self.shot()
        self.click(176, 381)
        self.click(110, 435)
        assert not m.inbox and m.side == 0
        self.key("d", "text d")
        self.shot("draft")
        self.mark("gents")
        self.change(0, "e")
        assert guest.state[0]["draft"] == "de"
        self.shot("review")
        self.click(96, 188)
        assert m.view == "Terminal"
        self.equivalent("space")
        maps = [(48, 186, 71, 202), (279, 70, 302, 86)]
        before = [self.pic.crop(box) for box in maps]
        self.drag(799, 437, 919, 437, "resize")
        assert m.width == 655
        m.refresh()
        for box, pic in zip(maps, before):
            assert ImageChops.difference(pic, self.pic.crop(box)).getbbox()
        self.equivalent("maps")
        self.drag(318, 132, 1140, 355, "swap")
        assert m.slots == [1, 0]
        # Match the interactive loop: both PTYs reflow on a committed swap.
        # Comparing the pre-resize grid to the recovered one tests the wrong state.
        m.shells.wait_for(0, "lab $ za")
        m.refresh()
        assert "lab $ za" in m.lines[0] and "GENTRIX CUT OK" in m.lines[1]
        self.equivalent("moved")
        self.mark("reverse")
        original = m.lines.copy()
        origin = self.pic
        assert self.key("F8", "f8") == "park"
        assert all(
            r.split()[2] == "parked" for r in m.shells.request("list").splitlines()[2:]
        )
        for i in range(1, 7):
            self.render(
                "park", origin, i / 10, check=True, label="turn" if i == 6 else None
            )
        self.key("q", "text q")
        parked = self.scene.paint()
        t = monotonic()
        assert self.key("F9", "f9") == "recover"
        # Reverse from the last displayed deformation, without jumping to the shelf.
        # Repaint the restored shell, never replay the key received while parked.
        for i in range(5, 0, -1):
            self.render(
                "recover",
                parked,
                1 - i / 10,
                check=True,
                label="undo" if i == 4 else None,
            )
            if i == 5:
                row["first_reverse_ms"] = ms(t)
        self.equivalent("restored")
        row["return_ms"] = ms(t)
        assert m.lines == original and m.slots == [1, 0] and m.width == 655
        self.mark("reduced")
        self.scene.reduced = True
        first = self.shot()
        self.shot()
        assert not ImageChops.difference(
            first.crop(crop), self.pic.crop(crop)
        ).getbbox()
        assert self.key("F8", "f8") == "park"
        self.shot("parked")
        assert self.key("F9", "f9") == "recover"
        self.equivalent("no-motion")
        self.scene.reduced = False
        for name in ("Iris", "Lotus", "Source"):
            self.mark(name)
            self.click(136, 799)
            assert m.theme == name
            self.equivalent(name.lower() + "-return")
        self.mark("profiles")
        self.click(670, 78)
        for x, ch in ((420, "b"), (1012, "c")):
            self.click(x, 140)
            self.key(ch, "text " + ch)
        self.shot("profiles")
        self.change(1, "r")
        assert [s["draft"] for s in guest.state] == ["b", "cr"]
        self.shot("returned-page")
        self.click(510, 74)
        assert guest.state[0]["draft"] == "de"
        self.shot()
        self.click(323, 76)
        m.refresh()
        assert m.lines == original
        self.equivalent("final")
        row.update(
            hits=self.scene.hits,
            misses=self.scene.misses,
            active=resources(self.proc.pid),
            cpu_ms=round(1000 * (clock(self.proc.pid) - cpu)),
            elapsed_ms=ms(start),
        )
        self.mark("rollback")
        back = Scene(m)
        back.measure = True
        back.frame = self.scene.frame
        self.scene = back
        self.key("x", "text x")
        m.shells.wait_for(0, "lab $ zax")
        m.refresh()
        assert m.lines[1] == original[1]
        self.shot("rollback")


def main(out, release, keeper, *names):
    if (
        not __debug__
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
        or os.environ["DISPLAY"] != ":754"
    ):
        raise ValueError("private seat only")
    project = fixture(out)
    screen = Surface()
    results = {}
    with (out / "private.log").open("w") as log, process(live.command(), log) as p:
        guest = live.Live(p)
        for name in names or HOSTS:
            assert name in HOSTS
            if name == "floem":
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            else:
                os.environ.pop("FLOEM_FORCE_TINY_SKIA", None)
            path = out / name
            path.mkdir()
            row = results[name] = dict(
                phase="setup",
                frames=[],
                events=[],
                checks=[],
                equivalent=[],
                crash_ms=[],
            )
            try:
                guest.reset()
                with ExitStack() as scope:
                    model = Session(path, keeper, project, guest)
                    scope.callback(model.shells.request, "stop")
                    scope.callback(model.close)
                    model.shells.request(
                        "send",
                        0,
                        data=b'clear; git status --short; echo; git diff --stat; echo; echo "Review the mobile hero in Changes."\r',
                    )
                    model.shells.request("send", 1, data=b"cat .build\r")
                    model.shells.wait_for(0, "Review the mobile hero in Changes.\n")
                    model.shells.wait_for(1, "GENTRIX CUT OK")
                    model.refresh()
                    with process(command(name, release), log) as proc:
                        Journey(
                            screen,
                            model,
                            path / "images" if name in ("egui", "gpui", "qt") else None,
                            row,
                            proc,
                        ).run()
                row["phase"] = "complete"
            except (
                AssertionError,
                RuntimeError,
                OSError,
                ValueError,
                sp.SubprocessError,
            ) as error:
                traceback.print_exc(file=log)
                log.flush()
                row["error"] = type(error).__name__
                print(name, repr(error), flush=True)
            print(name, row["phase"], len(row["checks"]), flush=True)
            (out / "results.json").write_text(
                json.dumps(results, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
