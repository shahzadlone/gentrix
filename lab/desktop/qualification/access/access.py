"""Run only through access.sh, in its own temporary X and bus session."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from queue import Empty
from time import sleep

assert os.environ["DISPLAY"] == ":196" and Path.cwd() == Path.home()
from input.probe import accessibility, service_process, tree, type_keys
from measure import Surface, attach
from run import PAGE, site, wait_for, workspace

# Observe native browser events, never set a value or dispatch an event.
page = PAGE.replace(
    b"size();report('ready');",
    b"""
for (const kind of ['compositionstart','compositionupdate','compositionend','focus','blur']) {
  $('draft').addEventListener(kind, e => report(kind + ':' + (e.data || '')));
}
size();report('ready');""",
)


def remote(*args):
    return subprocess.check_output(["fcitx5-remote", *args], text=True, timeout=3).strip()


def events(server):
    observed = []
    while True:
        try:
            e = server.events.get_nowait()
        except Empty:
            return observed
        observed.append([e["role"], e["event"], e["draft"]])


def run(client, bus, screen, reader, speech, server, desk):
    remote("-c")
    attach(desk, screen, client)
    sleep(0.7)
    results = {"client": client, "actions": []}
    speech.read()
    events(server)

    def act(name, action, delay=0.45):
        action()
        sleep(delay)
        assert reader.poll() is None
        nodes, missing = tree(bus)
        # Flat Review speaks a multiline terminal region as one utterance. Bound
        # each match by the next timestamp, not by the first line ending.
        lines = re.split(r"(?m)^\d\d:\d\d:\d\d\.\d+ - ", speech.read())
        utterances = []
        for line in lines:
            if line.startswith("SPEECH OUTPUT: '"):
                words = line.removeprefix("SPEECH OUTPUT: '").partition("'{")[0]
                utterances.append(" ".join(words.rstrip().removesuffix("'").split()))
        record = {
            "action": name,
            "speech": utterances,
            "events": events(server),
            "focused": [[r, n] for r, n, active, _ in nodes if active],
            "unavailable": len(missing),
        }
        results["actions"].append(record)
        print(client, record, flush=True)
        return record

    def click(x, y):
        return lambda: screen.click(x, y)

    def keys(*names):
        return lambda: type_keys(screen, names)

    act("Work", click(390, 434))
    act("Work where am I", keys("KP_Enter"))
    act("Tab", keys("Tab"))
    act("Shift+Tab", keys("Shift_L+Tab"))
    act("Review", click(930, 434))
    act("Review Tab", keys("Tab"))
    act("Vim", click(410, 700))
    act("Vim edit", keys("Shift_L+a", "space", "x"))
    results["vim_echo"] = desk.output[0].splitlines()[0].endswith(" x")
    act("Vim read line", keys("KP_Up"))
    act("Vim next word", keys("KP_Right"))
    act("Agent", click(100, 350))
    desk.expect("event terminal 1")
    act("Agent grid", click(410, 700))
    act("Agent edit", keys("m", "a", "p"))
    results["agent_echo"] = "map" in desk.output[1]
    act("Agent read line", keys("KP_Up"))
    before = desk.output.copy()
    pages = [("Work", 390, 700, "2"), ("Review", 930, 1250, "Escape")]
    if os.getenv("ACCESS_REVIEW_FIRST") == "1":
        pages.reverse()
    for name, x, button, end in pages:
        act(name + " focus", click(x, 434))
        remote("-s", "pinyin")
        sleep(0.3)
        state = remote("-n")
        rec = act(name + " ni", keys("n", "i"))
        rec["engine"] = state
        screen.grab(0, 0, 1344, 900).save(client + name + ".png")
        act(name + " " + end, keys(end))
        remote("-c")
        act(name + " check", click(button, 497))
    results["browser_preserved_grids"] = before == desk.output
    act("Agent refocus", click(410, 700))

    def draft():
        return next((s.strip() for s in desk.output[1].splitlines() if "map" in s), None)

    def vim():
        return desk.output[0].splitlines()[0]

    for name, letters, number, read in [("Agent", "ma", "2", draft), ("Vim", "hao", "1", vim)]:
        if name == "Vim":
            act("Shell", click(100, 290))
            desk.expect("event terminal 0")
            act("Vim refocus", click(410, 700))
        remote("-s", "pinyin")
        sleep(0.3)
        state = remote("-n")
        rec = act(name + " " + letters, keys(*letters))
        rec.update(engine=state, grid=read())
        screen.grab(0, 0, 1344, 900).save(client + name + ".png")
        selected = act(name + " " + number, keys(number))
        selected["grid"] = read()
        screen.grab(0, 0, 1344, 900).save(client + name + "Selected.png")
        remote("-c")
    results["final_agent"] = draft()
    results["final_vim"] = vim()
    # Electron showed the candidates without echo from the PTYs. Follow the
    # pane switch with an ordinary keystroke to locate any pending text.
    if client == "electron":
        act("Vim post-IME z", keys("z"), 0.8)
        results["after_z"] = {"vim": vim(), "agent": draft()}
        screen.grab(0, 0, 1344, 900).save(client + "AfterZ.png")
    results["dispatches"] = (
        Path("speechlog/speech-dispatcher.log").read_text().count("ALSA: Start of playback")
    )
    return results


def main(clients):
    wait_for(lambda: Path("speech.sock").is_socket(), "no private speech socket")
    screen = Surface()
    output = []
    with (
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility() as bus,
        service_process("orca", "--debug", "--debug-file", str(Path.cwd() / "reader.log")) as reader,
    ):
        wait_for(lambda: Path("reader.log").exists(), "Orca startup")
        sleep(1.4)
        with open("reader.log", encoding="utf-8") as speech, open("clients.log", "w") as log:
            for client in clients:
                with site(True, page) as server, workspace(server, log) as desk:
                    output.append(run(client, bus, screen, reader, speech, server, desk))
                    Path("results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    screen.conn.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("qt", "electron", "rune", "gpui"):
        sys.exit("choose one client per fresh session: qt, electron, rune or gpui")
    main(sys.argv[1:])
