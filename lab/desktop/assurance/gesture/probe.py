"""Exercise a pointer down, a changing workspace, and an observable local action."""

import argparse
import json
import os
import sys
import traceback
from contextlib import closing
from pathlib import Path
from select import select
from subprocess import SubprocessError
from time import monotonic, sleep

from Xlib import X
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "composition/pacing"))
from measure_pacing import (
    CLIENTS,
    Host,
    Surface,
    command,
    pane,
    process,
    stable,
    wait_for,
)

# Four visible arrangements. A new generation of 'home' deliberately looks identical.
SCENES = {
    "home": (512, "AB"),
    "grow": (608, "AB"),
    "swap": (512, "BA"),
    "park": (512, "--"),
}
LABELS = {"A": "Ridgeline", "B": "Review"}
CASES = (
    "steady",
    "neighbor",
    "cross",
    "swap",
    "return",
    "park",
    "escape",
    "other",
    "restore",
    "outside",
)


def fields(scene, mark):
    width, order = SCENES[scene]
    content = []
    for name, size in zip(order, (width, 1120 - width)):
        if name == "-":
            content.extend(["Parked"] + [""] * 10)
        else:
            content.extend(
                pane(
                    "AB".index(name),
                    size,
                    "Saved for " + LABELS[name] if mark == name else "Not saved",
                    False,
                )
            )
    return [
        str(width),
        "Laptop    /    Gentrix",
        "Hold to save a review note",
        "Ridgeline",
        "Review",
        "",
        "",
        *content,
        "Review notebook",
        *[""] * 14,
    ]


def strip(screen):
    image = screen.grab(224, 60, 1120, 448)
    return image.crop((0, 0, 1120, 49)).tobytes(), image.crop(
        (0, 381, 1120, 448)
    ).tobytes()


def target(scene, x, y):
    if not (224 <= x < 1344 and 60 <= y < 508):
        return None
    width, order = SCENES[scene]
    return order[int(x >= 224 + width)]


def trial(host, row, out):
    screen = host.screen
    conn = screen.conn
    refs = {}

    def show(scene, mark=None):
        host.paint(fields(scene, mark), (b"", b""))
        try:
            wait_for(lambda: strip(screen) == refs[scene, mark], "scene and note", 2)
        except TimeoutError:
            screen.grab(224, 60, 1120, 448).save(
                out / f"{row['name']}-mismatch.webp", lossless=True
            )
            raise

    def capture(key):
        if row["name"] == "qt":
            screen.grab(224, 60, 1120, 448).save(out / f"{key}.webp", lossless=True)

    for scene in SCENES:
        for mark in [None] if scene == "park" else [None, "A", "B"]:
            host.paint(fields(scene, mark), (b"", b""))
            refs[scene, mark] = stable(screen, strip)
    assert len(set(refs.values())) == len(refs), "ambiguous references"
    for case in CASES:
        row["phase"] = case
        for policy in row["order"]:
            show("home")
            if row["paced"]:
                sleep(0.032)
            x, y = (520 if case == "neighbor" else 784), (82 if row["header"] else 205)
            xtest.fake_input(conn, X.MotionNotify, x=x, y=y)
            conn.sync()
            assert host.owns_focus()
            if case == "cross":
                capture("down")
            xtest.fake_input(conn, X.ButtonPress, 1)
            conn.sync()
            try:
                assert select([host.proc.stdout], [], [], 1)[0], "no native press"
                event = host.proc.stdout.readline().split()
                assert event == [b"click", str(x).encode(), str(y).encode()], event
                assert screen.root.query_pointer().mask & X.Button1Mask
                pressed = target("home", int(event[1]), int(event[2]))
                generation = 0
                current = "home"
                lost = False
                # A departing target invalidates a pending gesture even if it returns.
                invalid = False
                path = {
                    "neighbor": ["grow"],
                    "cross": ["grow"],
                    "swap": ["swap"],
                    "return": ["swap", "home"],
                    "park": ["park", "home"],
                }.get(case, [])
                for current in path:
                    show(current)
                    if current == "park":
                        generation += 1
                    invalid |= target(current, x, y) != pressed
                if case == "restore":
                    # A view lease changes without altering a single visible pixel.
                    generation += 1
                    assert strip(screen) == refs["home", None]
                if case == "escape":
                    host.press("v")  # supported cancel intent in this fixture
                    invalid = True
                if case == "other":
                    # Switch X focus outside the presenter, then restore it before up.
                    screen.root.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                    conn.sync()
                    lost = not host.owns_focus()
                    assert lost
                    host.focus()
                if case == "outside":
                    xtest.fake_input(conn, X.MotionNotify, x=440, y=y + 5)
                conn.sync()
                assert strip(screen) == refs[current, None]
            finally:
                xtest.fake_input(conn, X.ButtonRelease, 1)
                conn.sync()
            start = monotonic()
            pointer = screen.root.query_pointer()
            assert not pointer.mask & X.Button1Mask
            released = target(current, pointer.root_x, pointer.root_y)
            chosen = released
            if policy == "bound" and (
                lost
                or invalid
                or generation
                or pressed != released
                or not host.owns_focus()
            ):
                chosen = None
            # Commit to a local notebook, never the running agent's input stream.
            folder = out / row["name"] / case / policy
            folder.mkdir(parents=True)
            if chosen:
                (folder / f"{chosen}-{generation}").write_text(
                    "Check the mobile layout."
                )
            notes = [p.name for p in folder.iterdir()]
            shown = next((n for n in LABELS if f"{n}-{generation}" in notes), None)
            show(current, shown)
            elapsed = round((monotonic() - start) * 1000, 2)
            if case == "cross":
                capture(policy)
            row["samples"].append(
                [case, policy, pressed, released, generation, shown, elapsed, notes]
            )
    host.press("v")
    row["phase"] = "complete"


def main():
    if (
        not __debug__
        or os.getenv("DISPLAY") not in (":754", ":755", ":842")
        or os.getenv("DISPLAY") != os.getenv("GENTRIX_PRIVATE_DISPLAY")
    ):
        sys.exit("private launcher required")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("names", nargs="*")
    p.add_argument("--paced", action="store_true")
    p.add_argument("--header", action="store_true")
    args = p.parse_args()
    screen = Surface()
    rows = {}
    assert set(args.names) <= set(CLIENTS)
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.names or CLIENTS:
            order = ["latest", "bound"]
            if (CLIENTS.index(name) % 2 == 0) == (
                os.environ["GENTRIX_BACKEND"] == "gpu"
            ):
                order.reverse()
            row = rows[name] = {
                "name": name,
                "order": order,
                "phase": "calibration",
                "samples": [],
            }
            row.update(paced=args.paced, header=args.header)
            try:
                with process(command(name, args.release), log) as proc:
                    trial(Host(screen, proc), row, args.out)
            except (
                OSError,
                RuntimeError,
                ValueError,
                AssertionError,
                SubprocessError,
            ) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(name, row["phase"], len(row["samples"]), flush=True)
            (args.out / "results.json").write_text(
                json.dumps(rows, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    main()
