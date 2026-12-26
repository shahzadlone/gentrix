"""A completed line is not a drained terminal. Release the next prompt on either side of park."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys

from launch import HOSTS, Session, command, process
from probe import Run, Surface


def compare(stage, gate, pid, index, late):
    model = stage.m
    shells = model.shells
    draft = model.lines[1]
    line = f"mark-{pid}-{index}\n"
    prompt = f"ready-{pid}-{index}>"
    # The FIFO lets the test release a prompt *without* issuing PTY input.
    # Its commands contain neither expanded witness, even when echoed.
    shells.request(
        "send",
        0,
        data=(
            f'i={index}; echo mark-$$-$i; read -r -t 30 <gate && PS1="ready-$$-$i>"\r'
        ).encode(),
    )
    initial = shells.wait_for(0, line)
    assert prompt not in initial
    if not late:
        os.write(gate, b"go\n")
        shells.wait_for(0, line + prompt)
    model.refresh()
    before = model.lines[0]
    stage.render(check=True)
    stage.key("F8", "f8")
    assert model.parked
    stage.render(check=True)
    if late:
        os.write(gate, b"go\n")
    ready = shells.wait_for(0, line + prompt)
    # A normal key while parked must not reach either shell.
    stage.key("x", "text x")
    stage.key("F9", "f9")
    assert not model.parked
    model.refresh()
    after = model.lines[0]
    stage.render(check=True)
    result = dict(
        when="parked" if late else "visible",
        unchanged=before == after,
        at_prompt=after == ready,
        draft=model.lines[1] == draft,
        once=after.count(line) == 1,
    )
    assert (
        result["unchanged"] != late
        and result["at_prompt"]
        and result["draft"]
        and result["once"]
    )
    return result


def main(root, release, keeper):
    assert os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"] == ":842"
    screen = Surface()
    results = {}
    for n, name in enumerate(HOSTS):
        folder = root / name
        folder.mkdir(mode=0o700)
        os.mkfifo(folder / "gate", 0o600)
        with ExitStack() as scope:
            gate = os.open(folder / "gate", os.O_RDWR)
            scope.callback(os.close, gate)
            model = Session(folder, keeper, folder)
            scope.callback(model.shells.request, "stop")
            scope.callback(model.close)
            shells = model.shells
            shells.request("send", 0, data=b"echo start-$$\r")
            start = shells.wait_for(0, "\nstart-")
            pid = int(start.split("\nstart-")[-1].splitlines()[0])
            shells.request("send", 1, data=b"echo unsent")
            shells.wait_for(1, "echo unsent")
            model.refresh()
            if name == "floem":
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            log = scope.enter_context((folder / "private.log").open("w"))
            proc = scope.enter_context(process(command(name, release), log))
            row = dict(frames=[], events=[], checks=[], phase="gate")
            stage = Run(screen, model, None, row, proc)
            stage.render(check=True)
            stage.host.focus()
            order = (True, False) if n % 2 else (False, True)
            results[name] = [
                compare(stage, gate, pid, i, late) for i, late in enumerate(order)
            ]
            print(name, "passed both prompt orderings", flush=True)
    (root / "results.json").write_text(
        json.dumps(results, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
