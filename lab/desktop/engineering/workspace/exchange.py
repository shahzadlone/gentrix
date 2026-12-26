"""Dispatch real restored views through each presentation boundary, never simulate a live prompt."""

import argparse
import json
import os
import subprocess as sp
import traceback
from pathlib import Path
from time import monotonic

from PIL import Image, ImageChops, ImageDraw, ImageStat
from launch import HOSTS, Scene, command, present, process
from session import HERE
from probe import Host, Surface, wait_for, ms


class Reader(Scene):
    """Read-only companion for disconnected work, not a second terminal emulator."""

    def __init__(self):
        super().__init__(None)
        self.base = "#0b0b0b"
        self.panel = "#141414"
        self.linecolor = "#333735"
        self.ink = "#e8eeeb"
        self.muted = "#a5afa9"
        self.accent = "#3ce487"

    def start(self):
        self.im = Image.new("RGB", (1344, 900), self.base)
        self.draw = ImageDraw.Draw(self.im)
        self.icon("weave", 22, 35, 33, self.accent)
        self.title(65, 35, "Gentrix", 24)
        self.line(0, 70, 1344, 70)
        self.t(1307, 35, "Recovery   /   Read only", self.muted, 14, align="r")

    def restored(self, v):
        self.start()
        space = v["space"]
        tab = v["tab"]
        self.title(38, 122, space["title"], 28)
        self.mono(40, 169, f"SPACE {space['number']}    /    PARENT {space['parent']}")
        self.t(40, 216, tab["title"], self.accent, 16, 620)
        self.mono(
            390, 216, f"REVISION {tab['revision']}     /     SPLIT {tab['split']}%"
        )
        width = round(1252 * tab["split"] / 100)
        for i, (x, w) in enumerate(((40, width), (52 + width, 1252 - width))):
            pane = v["panes"][i]
            self.box(x, 260, w, 512, self.panel, 12, self.linecolor)
            self.icon("shell" if i == 0 else "nested", x + 26, 302, 20, self.accent)
            self.t(x + 60, 302, pane["title"], self.ink, 15)
            self.line(x + 1, 350, x + w - 2, 350)
            self.title(x + 27, 410, "Session unavailable", 24)
            self.t(x + 28, 457, "The computer restarted.", self.muted, 15)
            self.t(
                x + 28,
                487,
                "Review previous effects before starting again.",
                self.muted,
                15,
            )
            self.mono(x + 28, 725, "NO INPUT    /    JOB STATUS UNKNOWN", self.accent)
        self.mono(40, 831, "Saved layout only    /    No command was run again.")
        return self.im

    def cut(self, app, engine, frame):
        self.start()
        self.mono(39, 114, "TERMINAL HISTORY", self.accent)
        self.title(38, 163, app, 32)
        self.mono(40, 211, frame["label"], self.accent, 16)
        self.mono(40, 247, f"{frame['cols']} x {frame['rows']}")
        for i, client in enumerate(("Ghostty", "Alacritty", "WezTerm")):
            on = client == engine
            if on:
                self.box(27, 316 + i * 48, 210, 40, "#122b1c", 9, "#225836")
            self.t(42, 336 + i * 48, client, self.accent if on else self.muted, 15, 600)
        self.box(275, 96, 1041, 742, self.panel, 10, self.linecolor)
        for i, ln in enumerate(frame["lines"]):
            if ln:
                self.mono(298, 133 + i * 21, ln, self.ink, 14)
        self.mono(279, 870, "Recorded application output   /   No live terminal input")
        return self.im


def prepare(corpus):
    view = Reader()
    items = []
    for app, by_engine in corpus.items():
        for engine, stages in by_engine.items():
            for frame in stages:
                if frame["marker"]:
                    assert any(frame["marker"] in line for line in frame["lines"])
                items.append(
                    (
                        app,
                        engine,
                        frame["label"],
                        bool(frame["marker"]),
                        view.cut(app, engine, frame),
                    )
                )
    assert {e for _, e, *_ in items} == {"Ghostty", "Alacritty", "WezTerm"}
    return items


def display(host, expected, index):
    view = expected.copy()
    color = (index * 71 % 256, index * 43 % 256, 129)
    view.paste(color, (1315, 869, 1325, 879))
    tick = monotonic()
    present(host.proc, view)
    if not host.window:
        wait_for(host.locate, "attachment", 20)

    def current():
        return (
            max(
                abs(x - y)
                for x, y in zip(
                    color, host.screen.grab(1320, 874, 1, 1).getpixel((0, 0))
                )
            )
            <= 3
        )

    wait_for(current, "witness", 3)
    duration = ms(tick)
    observed = host.screen.grab(0, 0, 1344, 900)
    delta = ImageChops.difference(view, observed)
    err = max(ImageStat.Stat(delta).mean)
    # No compositor filtering on this route. Check the text itself, not just a frame tag.
    text_box = (276, 100, 1315, 837)
    histogram = delta.crop(text_box).histogram()
    outlying = sum(count for level, count in enumerate(histogram) if level % 256 > 8)
    if err > 1 or outlying > 100:
        raise AssertionError((index, err, outlying))
    return duration, round(err, 5), outlying, observed


def journey(screen, proc, name, record, stores, reboots, items, pics):
    h = Host(screen, proc)
    model = Reader()
    compare = None
    n = "qt" if name == "quick" else name
    for i, engine in enumerate(("sqlite", "defra")):
        record["phase"] = engine
        view = stores[engine][n]
        t = view["tab"]
        panes = view["panes"]
        assert [
            str(t["number"]),
            n,
            str(t["split"]),
            *[str(p["number"]) for p in panes],
        ] == reboots[n]
        if i:
            h.press("Right")
        latency, error, _, img = display(h, model.restored(view), i)
        crop = img.crop((0, 70, 1344, 850))
        if i:
            assert not ImageChops.difference(compare, crop).getbbox()
        else:
            compare = crop
        if pics and not i:
            img.save(pics / "layout.png")
        record[engine] = [latency, error]
    h.press("Left")
    record["restored"] = True
    for k, (app, engine, label, marked, picture) in enumerate(items):
        record["phase"] = app
        latency, error, drift, img = display(h, picture, k + 2)
        record["cuts"].append([latency, error, drift])
        if pics and app == "Neovim" and engine == "Ghostty" and label == "edit":
            img.save(pics / "editor.png")
    h.press("Right")
    record["phase"] = "complete"


def main(out, release, path, names):
    if not os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"] or os.environ[
        "DISPLAY"
    ] not in (":754", ":842"):
        raise RuntimeError("private stage required")
    db = json.loads((HERE.parent / "catalog/results.json").read_text())
    assert all(
        db[engine]["restore"]["view_source"] == "native"
        for engine in ("sqlite", "defra")
    )
    cold = json.loads((HERE.parent / "reboot/results.json").read_text())["views"]
    rows = {parts[1]: parts for parts in (line.split("|") for line in cold)}
    items = prepare(json.loads(path.read_text()))
    screen = Surface()
    cases = [list(item[:4]) for item in items]
    records = {}
    with (out / "log").open("w") as log:
        for name in names or HOSTS:
            if name not in HOSTS:
                raise ValueError(name)
            if name == "floem":
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            else:
                os.environ.pop("FLOEM_FORCE_TINY_SKIA", None)
            record = records[name] = {"phase": "start", "cuts": []}
            try:
                with process(command(name, release), log) as proc:
                    journey(
                        screen,
                        proc,
                        name,
                        record,
                        db["restored_views"],
                        rows,
                        items,
                        out if name == "qt" else None,
                    )
            except (
                AssertionError,
                ValueError,
                RuntimeError,
                sp.SubprocessError,
                OSError,
            ) as exc:
                traceback.print_exc(file=log)
                log.flush()
                record["error"] = type(exc).__name__
                print(name, repr(exc), flush=True)
            print(name, record["phase"], len(record["cuts"]), flush=True)
            (out / "results.json").write_text(
                json.dumps(dict(index=cases, clients=records), separators=(",", ":"))
                + "\n"
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for pos in ("out", "release", "path"):
        p.add_argument(pos, type=Path)
    p.add_argument("names", nargs="*")
    main(**vars(p.parse_args()))
