"""External companion alongside the unchanged interactive workspace and real keeper."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from time import sleep

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "workspace"))
sys.path.append(str(HERE.parents[1] / "proof/editor"))
from acceptance import HOSTS, Shells, Surface, button, click, desktop, layout, wait_for
from adaptation.access.observer import scan, retained
from boundaries.editing.measure_editing import reader
from effects.study import pinyin, remote, windows
from engineering.input.controls import layout as keymap, physical
from field import private
from input.probe import type_keys
from launch import process
from next.qt.reader import speech_output
from proof.editor.probe import exchange
from PIL import Image, ImageChops, ImageDraw, ImageStat
from scene import PALETTES, Scene
from Xlib import X

TARGETS = ("cedar好", "brookyz€é")
LABELS = ("Shell draft", "Build draft")


def captures(owner):
    return [owner.request("capture", i) for i in range(2)]


def panes(owner):
    rows = owner.request("list").splitlines()
    return [dict(zip(rows[1].split(), line.split(), strict=True)) for line in rows[2:]]


def line(capture):
    text = capture.rstrip("\n")
    assert text.startswith("lab $") and "\n" not in text
    return text.removeprefix("lab $").removeprefix(" ")


def focus(desk, pane):
    assert desk.host.owns_focus()
    slot = layout(desk.root)["slots"].index(pane)
    click(desk.screen, 430 + slot * 560, 332)
    wait_for(lambda: layout(desk.root)["active"] == pane, "pane activated", 4)


def engine(on):
    remote("-s", "pinyin") if on else remote("-c")
    sleep(0.18)
    return remote("-n") == "pinyin"


def layout_keys(screen, take):
    result = {"us": take("y")}
    keymap(screen, "de", "", 29, ord("z"))
    result["de"] = take(raw=(29,))
    result["euro"] = take(raw=(108, 26))
    keymap(screen, "us", "intl", 48, 0xFE51)
    result["dead"] = take(raw=(48,))
    result["accent"] = take(raw=(26,))
    keymap(screen, "us", "", 29, ord("y"))
    return result


class Desk:
    def __init__(self, args, screen, bus, speech):
        build, self.keeper, out, self.name = args
        self.screen, self.bus, self.speech = screen, bus, speech
        self.argv = [
            sys.executable, HERE.parent / "workspace/launch.py",
            "--keeper", self.keeper,
            "--client", self.name,
            "--build", build,
            "--reduced-motion",
        ]
        self.out = Path(out) / (self.name + ".json")
        self.opened = {"open_ms": []}
        self.fields = set()

    @contextmanager
    def trial(self, name):
        self.root = Path.cwd() / name
        self.root.mkdir(mode=0o700)
        try:
            yield
        finally:
            if (self.root / "layout.sqlite").exists():
                self.connect().request("stop")

    def connect(self):
        return Shells(self.root / "owner", self.keeper, layout(self.root)["epoch"])

    @contextmanager
    def present(self, resume=False):
        argv = [*self.argv, "--session", self.root]
        if not resume:
            argv.extend(["--project", self.root])
        with desktop(argv, sys.stderr, self.screen, self.opened) as self.host:
            self.owner = self.connect()
            for i in range(2):
                self.owner.wait_for(i, "lab $")
            sleep(0.35)
            assert self.host.owns_focus()
            yield
            click(self.screen, 1210, 78)
            assert self.host.proc.wait(timeout=10) == 0

    def readback(self, pane, value, focused):
        assert focused()
        sleep(0.2)
        self.speech.read()
        before = Path("dispatches").stat().st_size
        type_keys(self.screen, ["KP_Up"])
        sleep(0.5)
        words = list(speech_output(self.speech))
        print("line review", pane, words, flush=True)
        nodes, missing = scan(self.bus)
        return dict(
            named=bool(value) and any(LABELS[pane] in w and value in w for w in words),
            included=bool(value) and any(value in w for w in words),
            other=any(TARGETS[1 - pane] in w for w in words),
            speech=len(words), dispatches=Path("dispatches").stat().st_size - before,
            at=bool(value) and any(n.focused and n.text == value for n in nodes.values()),
            missing=missing, focus=focused(),
        )

    def native(self):
        row = {}
        with self.trial("direct"), self.present():
            focus(self, 0)
            engine(False)

            def take(*keys, raw=()):
                assert self.host.owns_focus()
                if raw:
                    physical(self.screen, *raw)
                else:
                    type_keys(self.screen, keys)
                sleep(0.34)
                return line(self.owner.request("capture", pane))

            pane = 0
            row["latin"] = take(*"cedar") == "cedar"
            row["pinyin"] = engine(True)
            pending = take(*"hao")
            row["held"] = pending == "cedar"
            row["raw_pending"] = pending == "cedarhao"
            chosen = take("space")
            engine(False)
            row["cjk"] = chosen == TARGETS[0]
            row["raw_hao"] = chosen.rstrip() == "cedarhao"
            row["review"] = self.readback(0, chosen.rstrip(), self.host.owns_focus)
            before = captures(self.owner)
            row["peer_blank"] = not line(before[1])
            pane = 1
            focus(self, pane)
            row["second_latin"] = take(*"brook") == "brook"
            edges = layout_keys(self.screen, take)
            row["layout"] = matches(edges)
            row["acute"] = "é" in edges["accent"]
            row["euro"] = "€" in edges["euro"]
            row["peer_stable"] = captures(self.owner)[0] == before[0]
        return row

    def rows(self):
        return [self.screen.grab(x, 169, 210, 29).convert("RGB") for x in (280, 820)]

    def strips(self, expected, stage):
        error = None

        def compare():
            nonlocal error
            current = self.rows()
            delta = max(difference(a, b) for a, b in zip(current, expected))
            if delta != error:
                print(stage, "strip error (thousandths)", delta, flush=True)
                error = delta
            return delta <= 100

        wait_for(compare, stage, 5)
        return error

    def swap(self, original):
        self.screen.move(313, 135)
        sleep(0.04)
        button(self.screen, True)
        try:
            sleep(0.25)
            self.screen.move(1090, 452)
            sleep(0.18)
        finally:
            button(self.screen, False)
        wait_for(lambda: layout(self.root)["slots"] == [1, 0], "physical pane swap", 4)
        return self.strips(original[::-1], "swapped")

    def park(self, hide):
        assert self.host.owns_focus()
        type_keys(self.screen, ["F8" if hide else "F9"])
        wait_for(lambda: self.parked(hide), "layout and keeper agree", 5)

    def parked(self, hide):
        return layout(self.root)["parked"] == hide and [
            p["STATE"] for p in panes(self.owner)
        ] == ["parked" if hide else "live"] * 2

    def guarded(self):
        row = {}
        with self.trial("guarded"):
            with self.present():
                owner = self.owner
                pids = [p["SHELL"] for p in panes(owner)]
                assert not any(map(line, captures(owner)))
                row["empty_error"] = self.strips([reference("lab $")] * 2, "empty")
                for pane in range(2):
                    focus(self, pane)
                    before = captures(owner)
                    editor = Editor(self, pane, False)
                    with editor.open():
                        stage = editor.compose()
                        row[LABELS[pane]] = stage
                        stage["quiet"] = captures(owner) == before
                        assert stage["quiet"]
                        packet = editor.take("F6")
                        stage["send"] = editor.stage(packet)
                        stage["repeated"] = editor.stage(packet)
                        assert stage["send"] == "written"
                    owner.wait_for(pane, "lab $ " + TARGETS[pane])
                    after = captures(owner)
                    stage["exact"] = line(after[pane]) == TARGETS[pane]
                    stage["peer"] = after[1 - pane] == before[1 - pane]
                    assert stage["exact"] and stage["peer"]
                initial = [reference(text.splitlines()[0]) for text in after]
                row["staged_error"] = self.strips(initial, "staged")
                row["swap_error"] = self.swap(initial)
                row["wrong_pane"] = editor.stage(packet)
                row["moved"] = captures(owner) == after
                row["host_line"] = self.readback(0, TARGETS[0], self.host.owns_focus)
                self.park(True)
                wait_for(
                    lambda: min(difference(a, b) for a in self.rows() for b in initial) > 1000,
                    "rows hidden", 4,
                )
                type_keys(self.screen, ["x"])
                row["parked"] = editor.stage(packet)
                denied = sp.run(
                    [*owner.prefix, "send", "0", owner.epoch],
                    input=b"x", capture_output=True, timeout=4,
                )
                row["keeper_denied"] = bool(
                    denied.returncode and b"parked" in denied.stderr
                )
                nodes, missing = scan(self.bus)
                row["park_at"] = dict(
                    exposed=sum(any(n.contains(t) for t in TARGETS) for n in nodes.values()),
                    missing=missing, retired=dict(retained(self.bus, self.fields, TARGETS)),
                )
                row["park_unchanged"] = captures(owner) == after
            with self.present(resume=True):
                row["same_owner"] = self.owner.epoch == owner.epoch
                row["reopened_parked"] = (
                    self.parked(True) and layout(self.root)["slots"] == [1, 0]
                )
                self.park(False)
                row["restore_error"] = self.strips(initial[::-1], "restored")
                row["same_shells"] = [p["SHELL"] for p in panes(self.owner)] == pids
                row["recovered"] = captures(self.owner) == after
                for pane in (1, 0):
                    focus(self, pane)
                    view = Editor(self, pane, True)
                    with view.open():
                        check = view.review()
                        frozen = view.take("x", "F6")
                        check["locked"] = (
                            frozen["commands"] == ["blocked"]
                            and frozen["text"] == TARGETS[pane]
                        )
                        row[LABELS[pane]]["restored"] = check
                row["no_change"] = captures(self.owner) == after
        return row


def reference(text):
    # Use the renderer itself, not a potentially stale GPU frame as the oracle.
    _, panel, ink, *_ = PALETTES["Source"]
    strip = Image.new("RGB", (210, 29), panel)
    scene = Scene(None)
    scene.draw = ImageDraw.Draw(strip)
    scene.mono(1, 14, text.rstrip(), ink, 13)
    return strip


def difference(a, b):
    # Thousandths of an 8-bit step; the worst channel in each complete strip.
    return round(1000 * max(ImageStat.Stat(ImageChops.difference(a, b)).mean))


def matches(steps):
    suffixes = {"us": "y", "de": "yz", "euro": "yz€", "dead": "yz€", "accent": "yz€é"}
    return {key: steps[key] == "brook" + suffix for key, suffix in suffixes.items()}


class Editor:
    def __init__(self, desk, pane, review):
        self.desk, self.pane, self.readonly = desk, pane, review
        self.owner = desk.owner
        self.sent = False
        self.screen = desk.screen
        self.expected = TARGETS[pane]

    def focused(self):
        return self.screen.conn.get_input_focus().focus == self.window

    def node(self, focused=True):
        nodes, _ = scan(self.desk.bus)
        for address, n in nodes.items():
            if (
                n.name == LABELS[self.pane]
                and n.text is not None
                and n.showing
                and (not focused or n.focused)
            ):
                self.desk.fields.add(address)
                return n

    @contextmanager
    def open(self):
        desk = self.desk
        state = layout(desk.root)
        assert state["active"] == self.pane and desk.parked(False)
        slot = state["slots"].index(self.pane)
        value = line(self.owner.request("capture", self.pane))
        assert value == (self.expected if self.readonly else "")
        request = dict(
            text=value,
            x=270 + 540 * slot,
            pane=self.pane,
            name=LABELS[self.pane],
            review=self.readonly,
        )
        with process([sys.executable, HERE / "field.py"], sys.stderr) as self.proc:
            xid = exchange(self.proc, request)
            conn = self.screen.conn
            self.window = conn.create_resource_object("window", xid)
            wait_for(lambda: self.node(False), "registered entry", 5)
            self.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            conn.sync()
            wait_for(self.focused, "focused companion", 3)
            exchange(self.proc, {"activate": True})
            wait_for(self.node, "AT focus", 4)
            sleep(0.22)
            yield
        desk.host.focus()

    def take(self, *keys, raw=()):
        assert self.focused()
        if raw:
            physical(self.screen, *raw)
        else:
            type_keys(self.screen, keys)
        sleep(0.29)
        return exchange(self.proc, {})

    def stage(self, packet):
        state = layout(self.desk.root)
        if state["parked"]:
            return "parked"
        if state["active"] != self.pane or packet["pane"] != self.pane:
            return "pane"
        if self.readonly or self.sent or self.owner != self.desk.owner:
            return "closed"
        if not packet["focus"] or not self.focused():
            return "focus"
        if packet["pending"] or packet["commands"] != ["stage"] or packet["editable"]:
            return "not ready"
        text = packet["text"]
        # Only the two fixed, printable, single-line fixtures are admissible in this lab.
        if text != self.expected or self.node().text != text:
            return "different"
        if not self.desk.parked(False) or line(self.owner.request("capture", self.pane)):
            return "occupied"
        self.sent = True
        payload = text.encode()
        response = self.owner.request("send", self.pane, data=payload)
        assert response == f"written {len(payload)}\n"
        return "written"

    def review(self):
        result = self.desk.readback(self.pane, self.expected, self.focused)
        packet = exchange(self.proc, {})
        result["entry"] = (
            packet["text"] == self.expected and packet["focus"] and not packet["pending"]
        )
        return result

    def compose(self):
        engine(False)
        row = {}
        if self.pane == 0:
            self.take(*"cedarx")
            row["assist"] = self.node().select("cedarx", 5, 6)["verified"]
            row["edit"] = self.take("BackSpace")["text"] == "cedar"
            row["pinyin"] = engine(True)
            first = self.take("n", "i")
            row["preedit"] = first["pending"] and first["text"] == "cedar"
            blocked = self.take("F6")
            row["blocked"] = (
                blocked["commands"] == ["blocked"] and self.stage(blocked) == "not ready"
            )
            cancel = self.take("Escape")
            row["cancel"] = not cancel["pending"] and cancel["text"] == "cedar"
            second = self.take(*"hao")
            row["held"] = second["pending"] and second["text"] == "cedar"
            row["popup"] = any(
                w.get_attributes().override_redirect
                and 135 < g.width < 830
                and 12 < g.height < 340
                for w, g in windows(self.screen)
            )
            self.take("space")
            engine(False)
        else:
            self.take(*"brook")

            def committed(*keys, **kwargs):
                return self.take(*keys, **kwargs)["text"]

            row["layout"] = matches(layout_keys(self.screen, committed))
        row["draft"] = self.review()
        return row


def main(args):
    root = Path.cwd()
    if (
        not __debug__
        or not private()
        or root.name not in HOSTS
        or root.name != args[-1]
        or os.environ["ALSA_CONFIG_PATH"] != str(root / "alsa.conf")
    ):
        sys.exit("run through run.sh only")
    (plugin,) = Path(os.environ["ACCESS_PREFIX"]).glob("lib/gtk-3.0/*/immodules/im-fcitx5.so")
    with open("gtk.cache", "wb") as stream:
        sp.run(["gtk-query-immodules-3.0", plugin], stdout=stream, check=True)
    os.environ["GTK_IM_MODULE_FILE"] = str(root / "gtk.cache")
    screen = Surface()
    try:
        with reader(root) as (bus, speech), pinyin(sys.stderr):
            assert "Screen reader on." in list(speech_output(speech))
            desk = Desk(args, screen, bus, speech)
            row = dict(name=desk.name, native=desk.native(), companion=desk.guarded())
            row["dispatches"] = Path("dispatches").stat().st_size
    finally:
        screen.conn.close()
    desk.out.write_text(json.dumps(row, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
