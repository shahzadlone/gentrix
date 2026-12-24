"""Exercise physical key paths on run.sh's disposable X server and accessibility bus."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from queue import Empty
from time import sleep

import dbus
from input.probe import AT, REGISTRY, accessibility, service_process, type_keys
from measure import Surface, attach
from run import PAGE, site, wait_for, workspace
from Xlib import X

GUEST = PAGE.replace(
    b"size();report('ready');",
    b"""
for (const name of ['compositionstart','compositionupdate','compositionend','focus','blur'])
  $('draft').addEventListener(name, e => report(name + ':' + (e.data || '')));
size();report('ready');""",
)


def remote(*args):
    return subprocess.check_output(["fcitx5-remote", *args], text=True, timeout=3).strip()


def terminal(bus, address=REGISTRY):
    obj = bus.get_object(*address, introspect=False)
    node = dbus.Interface(obj, AT + "Accessible")
    name = obj.Get(AT + "Accessible", "Name", dbus_interface=dbus.PROPERTIES_IFACE, timeout=1)
    if name in ("Shell terminal", "Codex terminal") and node.GetState()[0] & (1 << 12):
        result = {"name": str(name), "role": str(node.GetRoleName())}
        if AT + "Text" in node.GetInterfaces():
            caret = int(obj.Get(AT + "Text", "CaretOffset", dbus_interface=dbus.PROPERTIES_IFACE))
            text = dbus.Interface(obj, AT + "Text")
            # AT-SPI TEXT_BOUNDARY_LINE_START. Do not reconstruct a line from the owner.
            line, start, end = text.GetTextAtOffset(caret, 5)
            result.update(
                caret=caret,
                bounds=[int(start), int(end)],
                line=str(line).rstrip(),
                at_caret=str(text.GetText(caret, caret + 1)),
                rect=[int(i) for i in text.GetCharacterExtents(caret, 0)],
            )
        return result
    for child in node.GetChildren(timeout=1):
        try:
            result = terminal(bus, tuple(child))
        except dbus.DBusException as exc:
            if exc.get_dbus_name() not in {
                "org.freedesktop.DBus.Error.UnknownMethod",
                "org.freedesktop.DBus.Error.UnknownObject",
            }:
                raise
            continue
        if result:
            return result
    return None


def speech_output(log):
    for line in re.split(r"(?m)^\d\d:\d\d:\d\d\.\d+ - ", log.read()):
        if line.startswith("SPEECH OUTPUT: '"):
            words = line.removeprefix("SPEECH OUTPUT: '").partition("'{")[0]
            yield " ".join(words.rstrip().removesuffix("'").split())


def run(client, bus, reader, speech, desk):
    screen = Surface()
    remote("-c")
    attach(desk, screen, client)
    sleep(0.8)
    speech.read()
    actions = []

    def act(name, *keys, click=None, switch=None, capture=False):
        if click:
            screen.click(*click)
            if keys:
                sleep(0.35)
        if switch:
            switch.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            screen.conn.sync()
        if keys:
            type_keys(screen, keys)
        sleep(0.48)
        assert reader.poll() is None
        record = {
            "action": name,
            "speech": list(speech_output(speech)),
            "terminal": terminal(bus),
            "events": [],
        }
        while True:
            try:
                e = desk.server.events.get_nowait()
            except Empty:
                break
            record["events"].append([e["role"], e["event"], e["draft"]])
        for i, label in enumerate(["vim", "agent"]):
            _, _, col, row, _ = desk.frames[i]["grid"].split()
            lines = desk.output[i].split("\n")
            record[label] = {"row": int(row), "column": int(col), "line": lines[int(row)]}
        if capture:
            screen.capture(Path(name + ".webp"))
        actions.append(record)
        Path("results.json").write_text(json.dumps(actions, ensure_ascii=False, indent=2) + "\n")
        print(name, flush=True)
        return record

    def pinyin(name, letters):
        remote("-s", "pinyin")
        sleep(0.3)
        engine = remote("-n")
        act(name, *letters, capture=True)["engine"] = engine

    act("Work", click=(390, 434))
    act("Vim", click=(410, 700))
    act("Vim word", "3", "j", "w")
    act("Vim current line", "KP_Up")
    act("Vim next word", "KP_Right")
    act("Vim next row", "j")
    act("Vim second line", "KP_Up")
    act("Vim append", "Shift_L+a", "space", "x")
    act("Vim edited line", "KP_Up")
    act("Codex", click=(100, 350))
    desk.expect("event terminal 1")
    act("Draft", "m", "a", "p", "space", "t", "r", "a", "i", "l", click=(410, 700))
    act("Draft current line", "KP_Up")
    act("Draft left", "Left", "Left")
    act("Draft current word", "KP_Begin")
    act("Draft current character", "KP_Down")
    act("Draft line again", "KP_Up")
    act("Draft end", "End")
    pinyin("Draft composing", "ma")
    act("Switch to Vim", click=(100, 290))
    desk.expect("event terminal 0")
    remote("-c")
    act("Vim after switch", "z")
    pinyin("Vim composing", "hao")
    act("Park", click=(1250, 30))
    desk.expect("event park 1")
    act("Recover", click=(1250, 30))
    desk.expect("event park 0")
    remote("-c")
    act("Draft after park", "b", click=(100, 350))
    pinyin("Draft before blur", "ni")
    win = screen.conn.get_input_focus().focus
    sink = screen.root.create_window(0, 0, 1, 1, 0, X.CopyFromParent, X.InputOnly)
    sink.map()
    act("Window blur", switch=sink)
    act("Window return", switch=win, capture=True)
    sink.destroy()
    remote("-c")
    act("Draft after blur", "c")
    pinyin("Draft before browser", "ma")
    act("Work reentry", click=(390, 434))
    remote("-c")
    act("Work ordinary", "w")
    pinyin("Work composing", "ni")
    act("Work park", click=(1250, 30))
    desk.expect("event park 1")
    act("Work recover", click=(1250, 30))
    desk.expect("event park 0")
    remote("-c")
    act("Work check", click=(700, 497))
    act("Draft after browser", "d", click=(410, 700))
    pinyin("Draft candidate", "ma")
    act("Draft commit", "2", capture=True)
    remote("-c")
    act("Vim after commit", "q", click=(100, 290))
    pinyin("Vim candidate", "hao")
    act("Vim commit", "1", capture=True)
    remote("-c")
    act("Vim final", "v")
    act("Draft final", "f", click=(100, 350))
    act("Draft final line", "KP_Up")
    # Separate unpaced press from settled handoffs. Do not conflate a missed
    # ordinary key with the disposition of an IME composition.
    for label, y, key in [("Vim", 290, "u"), ("Draft", 350, "g")]:
        screen.click(100, y)
        act(label + " immediate", key)
        act(label + " settled", key)
    screen.conn.close()


def main(build):
    assert os.environ["DISPLAY"] == ":199" and Path.cwd() == Path.home()
    assert build in {"stock", "variant", "variant-raster", "gpui"}
    if build.startswith("variant"):
        os.environ["ACCESS_QT"] = os.environ["QT_VARIANT"]
    if build.endswith("-raster"):
        os.environ["QT_QUICK_BACKEND"] = "software"
    wait_for(lambda: Path("speech.sock").is_socket(), "private dispatcher")
    with (
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
        service_process("orca", "--debug", "--debug-file", str(Path.cwd() / "reader.log")) as reader,
    ):
        wait_for(lambda: Path("reader.log").exists(), "Orca startup")
        sleep(1.4)
        with (
            open("reader.log") as speech,
            open("clients.log", "w") as log,
            site(True, GUEST) as server,
            workspace(server, log) as desk,
        ):
            run("gpui" if build == "gpui" else "qt", bus, reader, speech, desk)


if __name__ == "__main__":
    main(sys.argv[1])
