"""Measure the pane interior when the header changes and again after a quiet interval."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from time import sleep

from probe import CLIENTS, Host, Surface, X, command, fields, hidden, process, wait_for
from PIL import ImageChops


def changed(a, b):
    delta = ImageChops.difference(a, b)
    red, green, blue = delta.split()
    return (
        delta.width * delta.height
        - ImageChops.lighter(ImageChops.lighter(red, green), blue).histogram()[0]
    )


def main(root, release):
    assert os.environ["DISPLAY"] == os.environ["GENTRIX_PRIVATE_DISPLAY"] == ":842"
    screen = Surface()

    def read():
        return screen.grab(245, 78, 390, 390).convert("RGB")

    def paint(desk, frame):
        desk.paint(frame, (b"", b""))
        first = read()
        sleep(0.1)
        return first, read()

    results = {}
    with ExitStack() as scope:
        log = scope.enter_context((root / "private.log").open("w"))
        desks = {}
        for name in CLIENTS:
            proc = scope.enter_context(process(command(name, release), log))
            desk = desks[name] = Host(screen, proc)
            desk.paint(fields(name, 560, "Attached", "Ready"), (b"", b""))
            hidden(desk)
            results[name] = []
        for epoch in range(8):
            for i, (name, desk) in enumerate(desks.items()):
                desk.window.map()
                wait_for(
                    lambda: desk.window.get_attributes().map_state == X.IsViewable,
                    "mapped",
                    5,
                )
                width = 448 if (i + epoch) % 2 else 672
                content = "\n".join(
                    f"{name} job {epoch:02} · completed line {j}" for j in range(10)
                )
                active = fields(name, width, "Active", content)
                before, steady = paint(desk, active)
                desk.focus()
                desk.paint(fields(name, 560, "Parked", "Parked"), (b"", b""))
                sleep(0.1)
                covered = read()
                restored, final = paint(desk, active)
                results[name].append(
                    dict(
                        width=width,
                        early=changed(before, steady),
                        late=changed(restored, final),
                        cover=changed(steady, covered),
                        markers=changed(before, restored),
                        settled=changed(steady, final),
                        initial_to_final=changed(before, final),
                    )
                )
                hidden(desk)
    (root / "results.json").write_text(
        json.dumps(results, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
