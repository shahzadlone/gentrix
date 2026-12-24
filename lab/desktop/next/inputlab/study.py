"""Measure native key routing and reader output, never on a user display."""

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from queue import Empty
from time import sleep


def session(mode, client):
    from input.probe import accessibility, service_process, tree, type_keys
    from measure import Surface, attach
    from next.qt.reader import GUEST, remote, speech_output
    from run import Desk, site, wait_for, workspace
    from Xlib import X, error

    assert os.environ["DISPLAY"] in (":196", ":207") and Path.cwd() == Path.home()
    assert Path(os.environ["ALSA_CONFIG_PATH"]) == Path.cwd() / "alsa.conf"
    guest = GUEST.replace(
        b"size();report('ready');",
        b"""
for (const name of ['focus','blur']) $('check').addEventListener(name, () => report('button:' + name));
size();report('ready');""",
    )
    writes = []

    class Observer(Desk):
        def forward(self, proc, payload):
            if self.app is proc:
                index, data = payload.split()
                writes.append(
                    [["vim", "agent"][int(index)], bytes.fromhex(data).decode()]
                )
            super().forward(proc, payload)

    def windows():
        # Record mapped root children, not toolkit-internal candidate state.
        mapped = []
        for window in screen.root.query_tree().children:
            try:
                attrs = window.get_attributes()
                if attrs.map_state == X.IsViewable and attrs.win_class == X.InputOutput:
                    g = window.get_geometry()
                    if g.width > 8 and g.height > 8 and g.height < 800:
                        mapped.append([g.x, g.y, g.width, g.height])
            except error.BadWindow:
                continue
        return mapped

    def act(name, *keys, point=None, expect=None, delay=0.39, shot=False):
        if point:
            screen.click(*point)
        if expect:
            desk.expect("event " + expect)
        if keys:
            type_keys(screen, keys)
        sleep(delay)
        assert reader is None or reader.poll() is None
        assert desk.process.poll() is None
        nodes, missing = tree(bus)
        events = []
        while True:
            try:
                event = server.events.get_nowait()
            except Empty:
                break
            events.append([event["role"], event["event"], event["draft"]])
        with desk.lock:
            vim = desk.output[0].splitlines()[0]
            draft = next(
                (line.strip() for line in desk.output[1].splitlines() if "map" in line),
                None,
            )
            sent = writes.copy()
            writes.clear()
        actions[name] = {
            "speech": list(speech_output(speech)),
            "focus": [[role, n] for role, n, focused, _ in nodes if focused],
            "fields": [
                n for _, n, _, _ in nodes if n in ("Work draft", "Review draft")
            ],
            "unavailable": len(missing),
            "events": events,
            "sent": sent,
            "vim": vim,
            "agent": draft,
            "windows": windows(),
        }
        if shot:
            screen.capture(Path(name + ".webp"))
        print(mode, client, name, sent, flush=True)

    def compose(name, letters):
        remote("-s", "pinyin")
        sleep(0.28)
        engine = remote("-n")
        act(name, *letters, shot=True)
        actions[name]["engine"] = engine

    def switch(label, agent):
        act(
            label,
            point=(100, 350 if agent else 290),
            expect="terminal " + str(int(agent)),
            shot=True,
        )

    def park(name):
        act(name, point=(1250, 30), expect="park 1", shot=True)
        assert screen.seam() is None
        act(name + " key", "h")
        act(name + " tab", "Tab")
        act(name + " resume", point=(1250, 30), expect="park 0", shot=True)
        wait_for(screen.seam, "restored browsers")

    def save():
        count = (
            Path("speechlog/speech-dispatcher.log")
            .read_text()
            .count("ALSA: Start of playback")
        )
        Path("results.json").write_text(
            json.dumps(
                {"dispatches": count, "steps": actions}, ensure_ascii=False, indent=2
            )
            + "\n"
        )

    def edges():
        # Compare the first key to a settled second key, using the same
        # sidebar path and leaving the editor in Insert for the whole run.
        act("vim", point=(410, 700))
        act("insert", "Shift_L+a", "space", "x")
        wait_for(lambda: "INSERT" in desk.output[0], "insert mode")
        for i, delay in enumerate((0, 150, 50, 0, 50, 150)):
            for target, y, key in (("agent", 350, "g"), ("vim", 290, "u")):
                label = f"{i} {target}"
                screen.click(100, y)  # already includes 25 ms after release
                sleep(delay / 1000)
                act(label, key, delay=0.33)
                desk.expect("event terminal " + str(int(target == "agent")))
                actions[label]["extra_ms"] = delay
                act(label + " settled", key, delay=0.23)
        save()

    def cursor():
        # Does the reader track a later edit, not just the first focused row?
        act("vim", point=(410, 700))
        act("insert", "Shift_L+a", "space", "x")
        wait_for(lambda: "INSERT" in desk.output[0], "insert mode")
        act("vim line", "KP_Up")
        switch("agent", True)
        act("agent focus", point=(410, 700))
        act("draft", "m", "a", "p", "space", "t", "r", "a", "i", "l")
        act("agent line", "KP_Up")
        act("left", "Left", "Left")
        act("word", "KP_Begin")
        act("character", "KP_Down")
        act("edit", "q")
        act("edited line", "KP_Up")
        switch("return vim", False)
        act("vim edit", "y")
        act("vim second", "KP_Up")
        switch("return agent", True)
        act("again", "KP_Up")
        save()

    def parking():
        # Independent axes: hidden keystroke, resume, engine-off and a later key.
        act("vim", point=(410, 700))
        act("insert", "Shift_L+a", "space", "x")
        wait_for(lambda: "INSERT" in desk.output[0], "insert mode")
        for label in ("plain", "hidden", "restored", "escape"):
            act(label + " focus", point=(390, 434))
            remote("-c")
            sleep(0.35)
            act(label + " marker", "w")
            if label != "plain":
                compose(label + " hao", "hao")
                if label == "escape":
                    act(label + " escape", "Escape")
            act(label + " park", point=(1250, 30), expect="park 1", shot=True)
            assert screen.seam() is None
            act(label + " key", "h", shot=True)
            if label == "hidden":
                remote("-c")
                act("off hidden", delay=0.85)
            act(label + " resume", point=(1250, 30), expect="park 0", delay=0.65)
            wait_for(screen.seam, "restored browsers")
            remote("-c")
            act(label + " off", delay=0.85, shot=True)
            act(label + " probe", "u")
            act(label + " check", point=(700, 497))
        save()

    def boundary():
        # Repeat navigation with identical clicks after waiting for both pages.
        for number in (1, 2):
            label = f"work {number}"
            act(label, point=(390, 434))
            act(label + " tab", "Tab")
            act(label + " back", "Shift_L+Tab")
            act(label + " marker", "w")
        act("work check", point=(700, 497))
        act("vim", point=(410, 700))
        act("insert", "Shift_L+a", "space", "x")
        wait_for(lambda: "INSERT" in desk.output[0], "insert mode")
        switch("agent", True)
        act("agent focus", point=(410, 700))
        act("map", "m", "a", "p")
        compose("pending", "ni")
        act("to work", point=(390, 434), shot=True)
        act("number", "2")
        remote("-c")
        act("work handoff", point=(700, 497))
        switch("to vim", False)
        act("after switch", "z", shot=True)
        act("park focus", point=(390, 434))
        act("anchor", "a")
        act("hidden", point=(1250, 30), expect="park 1")
        assert screen.seam() is None
        for i in range(1, 11):
            act(f"tab {i}", "Tab", delay=0.25)
            act(f"key {i}", "h", delay=0.18)
        act("resume", point=(1250, 30), expect="park 0")
        wait_for(screen.seam, "restored browsers")
        act("resume marker", "u")
        act("work restored", point=(700, 497))
        act("review restored", point=(1250, 497))
        if client == "gpui":
            switch("repeat agent", True)
            act("repeat focus", point=(410, 700))
            for i in (1, 2, 3):
                compose(f"ma {i}", "ma")
                act(f"select {i}", "2")
                remote("-c")
                sleep(0.25)
        if client == "gtk":
            # Closing Fcitx on Review did not necessarily disable it in Work.
            # Switch modes only with the source itself focused.
            for end in ("off", "Escape", "2", "blur"):
                act(end + " focus", point=(390, 434))
                if end == "off":
                    remote("-c")
                    sleep(0.28)
                    act("off letters", "m", "a")
                else:
                    compose(end + " letters", "ma")
                    if end != "blur":
                        act(end + " finish", end)
                act(end + " leave", point=(930, 434), shot=True)
                act(end + " check", point=(700, 497))
        save()

    actions = {}
    wait_for(lambda: Path("speech.sock").is_socket(), "private dispatcher")
    screen = Surface()
    with (
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
        (
            nullcontext()
            if mode == "bare"
            else service_process(
                "orca", "--debug", "--debug-file", str(Path.cwd() / "reader.log")
            )
        ) as reader,
    ):
        if reader is not None:
            wait_for(lambda: Path("reader.log").exists(), "Orca startup")
        sleep(1.4)
        with (
            open("reader.log" if reader is not None else os.devnull) as speech,
            open("clients.log", "w") as log,
            site(True, guest) as server,
            workspace(server, log, Observer) as desk,
        ):
            remote("-c")
            attach(desk, screen, client)
            sleep(0.75)
            speech.read()
            controls = {
                "boundary": boundary,
                "parking": parking,
                "cursor": cursor,
                "edges": edges,
                "bare": edges,
            }
            if mode in controls:
                sleep(1.5)
                controls[mode]()
                screen.conn.close()
                return
            pages = [("work", 390, 700), ("review", 930, 1250)]
            if mode == "reverse":
                pages.reverse()
            for name, x, button in pages:
                act(name, point=(x, 434))
                act(name + " tab", "Tab")
                act(name + " back", "Shift_L+Tab")
                act(name + " marker", name[0])
                act(name + " focus", point=(x, 434))
                compose(name + " ni", "ni")
                act(name + " choose", "2" if name == "work" else "Escape")
                remote("-c")
                act(name + " check", point=(button, 497))
            act("vim", point=(410, 700))
            act("insert", "Shift_L+a", "space", "x")
            wait_for(lambda: "INSERT" in desk.output[0], "insert mode")
            act("vim line", "KP_Up")
            switch("agent", True)
            act("agent focus", point=(410, 700))
            act("map", "m", "a", "p")
            act("agent line", "KP_Up")
            compose("agent ma", "ma")
            act("agent choose", "2", delay=1.15, shot=True)
            remote("-c")
            if mode == "reverse":
                act("same pane", "k", shot=True)
            switch("to vim", False)
            act("after commit", "z", shot=True)
            compose("vim hao", "hao")
            act("vim choose", "1", delay=0.65, shot=True)
            remote("-c")
            act("vim flush", "v")
            switch("to agent", True)
            compose("pending", "ni")
            switch("pending switch", False)
            act("after switch", "2", shot=True)
            remote("-c")
            act("probe", "j")
            act("to work", point=(390, 434))
            compose("work ma", "ma")
            act("to review", point=(930, 434), shot=True)
            act("review number", "2")
            remote("-c")
            for name, _, button in pages:
                act(name + " handoff", point=(button, 497))
            act("park focus", point=(390, 434))
            if mode == "forward":
                compose("before park", "hao")
            else:
                act("before park", "b")
            park("hidden")
            remote("-c")
            act("resume marker", "u")
            for name, _, button in pages:
                act(name + " restored", point=(button, 497))
            act("grid", point=(410, 700))
            if mode == "reverse":
                compose("grid pending", "ma")
            park("grid hidden")
            remote("-c")
            act("grid resume marker", "t")
            act("grid verify", "s", point=(410, 700))
            save()
    screen.conn.close()


if __name__ == "__main__":
    if sys.argv[1] == "--session":
        session(*sys.argv[2:])
    else:
        subprocess.run(
            ["bash", Path(__file__).with_name("run.sh"), "--shared", *sys.argv[1:]],
            check=True,
        )
