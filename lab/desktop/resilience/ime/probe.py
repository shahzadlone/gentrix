"""Run through run.sh only: private XTEST, Fcitx, D-Bus, workspace and PTYs."""

import json
import os
import subprocess as sp
import sys
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import sleep

from Xlib import X

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [str(LAB), str(LAB / "proof/editor")]
from effects.study import client, focus, pinyin, remote, windows
from proof.editor.probe import (
    CLIENTS,
    TITLES,
    Composer,
    MeteredDesk,
    Projection,
    Surface,
    Workspace,
    command,
    exchange,
    process,
    type_keys,
    wait_for,
    workspace,
)


class Editor(Composer):
    @contextmanager
    def open(self):
        pane = self.desk.active
        assert self.active is None and not self.desk.parked and pane < 2
        text = self.desk.drafts[pane]
        anchor, caret = self.selection.get(pane, (len(text), len(text)))
        self.epoch += 1
        self.desk.host.covered = pane
        self.desk.draw()
        with process([sys.executable, str(HERE / "field.py")], self.log) as self.proc:
            xid = exchange(
                self.proc,
                {
                    "name": TITLES[pane],
                    "epoch": self.epoch,
                    "pane": pane,
                    "text": text,
                    "anchor": anchor,
                    "caret": caret,
                    "rect": self.rect(),
                },
            )
            self.window = self.screen.conn.create_resource_object("window", xid)
            wait_for(
                lambda: (
                    self.window.get_attributes().map_state == X.IsViewable
                    and self.geometry() == self.rect()
                ),
                "field mapped",
                3,
            )
            self.focus()
            # X focus precedes creation of GTK's asynchronous D-Bus input context.
            if not self.immediate:
                sleep(0.35)
            self.active = pane
            try:
                yield
            finally:
                self.active = None
                self.desk.host.covered = None
        self.desk.host.focus()


def popup(screen):
    return [
        [g.x, g.y, g.width, g.height]
        for w, g in windows(screen)
        if w.get_attributes().override_redirect
        and 135 < g.width < 830
        and 12 < g.height < 340
    ]


def mode(on):
    remote("-s", "pinyin") if on else remote("-c")
    sleep(0.14)
    return remote("-n")


def trial(row, desk, log, out, arm):
    reverse = arm in ("reverse", "defer-left")
    defer = arm in ("defer-left", "defer-right")
    screen = desk.host.screen
    edit = Editor(desk, None, log)
    edit.immediate = arm == "immediate"
    desk.drafts[:] = ["maple", "bay"]
    writes = sum(j.writes for j in desk.jobs)
    desk.draw()

    def take(stage, *keys):
        row["stage"] = stage
        if keys:
            edit.keys(*keys)
        sleep(0.16)
        sample = row[stage] = dict(
            edit.snapshot(), popup=popup(screen), focus=edit.focused()
        )
        if row["name"] == "qt" and stage in ("ni", "hao", "moved", "blur", "choose"):
            screen.grab(224, 405, 1120, 225).save(out / f"{stage}.webp", lossless=True)
        return sample

    def host(stage):
        sleep(0.13)
        row[stage] = {
            "focus": desk.host.owns_focus(),
            "popup": popup(screen),
            "drafts": desk.drafts.copy(),
        }

    with edit.open():
        row["left_engine"] = mode(True)
        take("left")
        take("ni", "n", "i")
        take("escape", "Escape")
        take("hao", "h", "a", "o")
        commit = take("space", "space")
        row["save"] = edit.accept(commit)
        take("pending", "m", "a")
        if reverse:
            take("before_blur", "Escape")
        desk.host.focus()
        late = take("blur")
        row["late"] = edit.accept(late)
    host("closed")
    if arm != "handoff":
        mode(False)
    desk.press("2")
    host("switch")
    with edit.open():
        row["right_engine"] = remote("-n") if arm == "handoff" else mode(True)
        take("right")
        take("digit", "2")
        if arm == "handoff":
            row["writes"] = sum(j.writes for j in desk.jobs) - writes
            row["prompts"] = desk.prompts
            return
        pending = None

        def resize(sample, target=None):
            nonlocal pending
            if target is not None:
                pending = target
            if defer and sample["layout"] != sample["text"]:
                return
            if pending is not None:
                desk.resize(pending)
                edit.snapshot(rect=edit.rect())
                wait_for(lambda: edit.geometry() == edit.rect(), "moved field", 2)
                pending = None

        second = take("second", "n", "i")
        target = 432 if reverse else 688
        resize(second, target)
        take("moved")
        if row["name"] == "qt":
            sleep(0.84)
            take("settled")
        take("next", "h")
        clear = take("clear", "Escape")
        resize(clear)
        choose = take("choose", "h", "a", "o")
        if defer:
            assert desk.split == target
            resize(choose, 528)
            resize(choose, 560)
            take("held")
            assert desk.split == target
        selected = take("first", "1")
        if defer:
            resize(selected)
            assert desk.split == 560 and pending is None
            take("applied")
        row["right_save"] = edit.accept(selected)
        take("parking", "m", "a")
        if reverse:
            take("before_park", "Escape")
        parked = take("f8", "F8")
        row["park_save"] = edit.accept(parked)
    desk.parked = True
    desk.draw()
    host("park")
    mode(False)
    desk.press("z")
    host("hidden")
    row["recover"] = desk.host.press("F8")
    desk.parked = False
    desk.draw()
    with edit.open():
        row["stale"] = edit.accept(parked)
        take("resumed")
        mode(False)
        row["latin_save"] = edit.accept(take("latin", "z"))
    desk.draw()
    mode(False)
    desk.press("1")
    with edit.open():
        take("returned")
    desk.draw()
    host("end")
    row["writes"] = sum(j.writes for j in desk.jobs) - writes
    row["prompts"] = desk.prompts


def native(row, screen, log, out, delay):
    with client(Path.home() / row["name"], False, log) as (proc, edits):
        focus(screen, proc)

        def take(stage, *keys):
            row["stage"] = stage
            if keys:
                type_keys(screen, keys)
            sleep(0.28)
            row[stage] = {
                "text": edits[-1],
                "popup": popup(screen),
                "events": edits[1:].copy(),
            }
            if stage == "ni":
                screen.grab(0, 0, 1000, 600).save(
                    out / f"{row['name']}.webp", lossless=True
                )
            assert proc.poll() is None

        mode(False)
        take("plain", "x")
        take("reset", "BackSpace")
        row["engine"] = mode(True)
        take("ni", "n", "i")
        take("escape", "Escape")
        mode(False)
        take("clean", "End", *(["BackSpace"] * len(edits[-1])))
        row["second_engine"] = mode(True)
        take("hao", "h", "a", "o")
        take("space", "space")
        if delay:
            sleep(1)
            take("settled")
            screen.grab(50, 70, 840, 420).save(
                out / f"{row['name']}-settled.webp", lossless=True
            )
        mode(False)
        take("off")
        take("latin", "z")


def main(packages, out, arm, *names):
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":781", ":782")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
        or Path.cwd() != Path.home()
    ):
        sys.exit("private launcher required")
    out = Path(out)
    cache = Path.home() / "gtk.cache"
    with cache.open("wb") as fp:
        sp.run(
            [
                "gtk-query-immodules-3.0",
                *Path(os.environ["ACCESS_PREFIX"]).glob(
                    "lib/gtk-3.0/*/immodules/im-fcitx5.so"
                ),
            ],
            stdout=fp,
            check=True,
        )
    os.environ["GTK_IM_MODULE_FILE"] = str(cache)
    controls = ["gtk", "tk", "swing", "qt", "electron"]
    standalone = arm in ("native", "delay")
    order = controls if standalone else list(CLIENTS)
    if arm in ("reverse", "defer-left"):
        order.reverse()
    assert set(names) <= set(order)
    rows = {}
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        log = stack.enter_context((out / "private.log").open("w"))
        stack.enter_context(pinyin(log))
        if not standalone:
            jobs = [
                stack.enter_context(workspace(None, log, MeteredDesk)) for _ in range(4)
            ]
        for name in names or order:
            row = rows[name] = {"name": name, "stage": "launch"}
            try:
                if standalone:
                    native(row, screen, log, out, arm == "delay")
                else:
                    with process(command(name, Path(packages)), log) as proc:
                        trial(
                            row,
                            Workspace(Projection(screen, proc), jobs, None),
                            log,
                            out,
                            arm,
                        )
                row["stage"] = "complete"
            except (
                AssertionError,
                RuntimeError,
                OSError,
                ValueError,
                sp.SubprocessError,
            ) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            print(arm, name, row["stage"], flush=True)
            (out / "records.json").write_text(
                json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
            )
    return int(any(r["stage"] != "complete" for r in rows.values()))


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
