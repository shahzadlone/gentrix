"""Hot-add a second headless Wayland output and withdraw it under a live workspace."""

import argparse
import io
import json
import os
import sys
import subprocess as sp
from contextlib import ExitStack
from pathlib import Path
from select import select
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageStat

D = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(D))
from adaptation.scale.probe import compositor, ipc, smoke
from adaptation.scale.collect import collect


def control(cmd):
    result = ipc(cmd)
    if not all(op["success"] for op in result):
        raise ValueError((cmd, result))


def read(output):
    raw = sp.check_output(["grim", "-o", output, "-t", "ppm", "-"], timeout=5)
    with Image.open(io.BytesIO(raw)) as pic:
        size = pic.size
        return size, pic.resize(smoke.SIZE, Image.Resampling.BOX)


def click(p, origin):
    tick = int(monotonic() * 1000) & 0xFFFFFFFF
    p.pointer.write(f"{origin + 810} {origin + 1344} {tick}\n".encode())
    p.pointer.flush()
    if not select([p.stdout], [], [], 0.65)[0]:
        return None
    event = p.stdout.readline().decode().strip().split()
    if not event or event[0] != "click":
        return None
    return list(map(int, event[1:]))


def bridge(stack, home, log):
    """Only the nested compositor can see this X11 screen. Never use a login display."""
    env = dict(os.environ, DISPLAY=":846", XAUTHORITY=str(home / "auth"))
    if Path("/tmp/.X11-unix/X846").exists() or Path("/tmp/.X846-lock").exists():
        raise RuntimeError("occupied X11 screen")
    (home / "auth").touch(mode=0o600)
    sp.run(
        ["xauth", "-q"],
        input=f"add :846 . {os.urandom(16).hex()}\n",
        text=True,
        env=env,
        check=True,
    )
    x = stack.enter_context(
        sp.Popen(
            [
                "Xwayland",
                ":846",
                "-auth",
                str(home / "auth"),
                "-geometry",
                "1344x900",
                "-noreset",
                "-nolisten",
                "tcp",
                "-glamor",
                "gl",
            ],
            env=env,
            stderr=log,
        )
    )
    stack.callback(x.terminate)
    deadline = monotonic() + 6
    while sp.run(
        ["xdpyinfo"], env=env, stdout=sp.DEVNULL, stderr=sp.DEVNULL
    ).returncode:
        if x.poll() is not None or monotonic() > deadline:
            raise RuntimeError("headless Xwayland did not start")
        sleep(0.05)
    env.pop("WAYLAND_DISPLAY")
    env.update(
        QT_QPA_PLATFORM="xcb",
        GDK_BACKEND="x11",
        RUNE_UNIX_BACKEND="x11",
        XDG_SESSION_TYPE="x11",
    )
    return env


def reference(directory):
    for label in ("source", "iris-theme", "lotus-theme"):
        with Image.open(directory / (label + ".png")) as img:
            assert img.size == smoke.SIZE
            yield (
                img.convert("RGBA").tobytes(),
                img.convert("RGB").resize((168, 112), Image.Resampling.BOX),
            )


def shot(p, work, row, output, index, phase, cold=False):
    mode = next(o for o in ipc("-t", "get_outputs") if o["name"] == output)
    origin = mode["rect"]["x"]
    factor = mode["scale"]
    split = smoke.CASES[index][1]
    if mode["rect"]["width"] != 1344 or mode["rect"]["height"] != 900:
        raise ValueError(mode["rect"])
    state = {
        "percent": int(factor * 100),
        "output": output,
        "origin": origin,
        "frames": [],
    }
    row["states"].append(state)
    if phase != "idle":
        p.stdin.write(
            p.reference[index][0] if p.reference else smoke.packet(index, split)
        )
        p.stdin.flush()
    deadline = monotonic() + (6 if cold else 1)
    while True:
        if p.poll() is not None:
            return False
        sleep(0.05)
        size, logical = read(output)
        if p.reference:
            icon = logical.resize((168, 112), Image.Resampling.BOX)
            error = max(
                ImageStat.Stat(ImageChops.difference(icon, p.reference[index][1])).mean
            )
            good = error < 3
        else:
            good = smoke.visible(logical, index, split)
        if phase == "idle" or good or monotonic() > deadline:
            break
    frame = {
        "phase": phase,
        "split": split,
        "matched": good,
        "size": size,
        "offset": (work / "server.log").stat().st_size,
    }
    if p.reference:
        frame["mae"] = round(error, 4)
    state["frames"].append(frame)
    if good and phase != "setup":
        frame["pointer"] = click(p, origin)
    if not good or cold:
        logical.save(work / f"{len(row['states'])}.png")
    return True


def trial(work, app, release, row, pictures, x11):
    first, second = "HEADLESS-1", "HEADLESS-2"
    with compositor(work, 100) as home, ExitStack() as stack:
        pointer = stack.enter_context(
            sp.Popen([work.parent / "pointer"], stdin=sp.PIPE, stdout=sp.PIPE)
        )
        stack.callback(pointer.kill)
        if (
            not select([pointer.stdout], [], [], 4)[0]
            or pointer.stdout.readline() != b"ready\n"
        ):
            raise RuntimeError("no pointer on headless seat")
        argv = smoke.command(app, release, home / "profile", None)
        if app == "electron" and not x11:
            argv[argv.index("--ozone-platform=x11")] = "--ozone-platform=wayland"
        log = stack.enter_context((work / "app.log").open("wb"))
        env = bridge(stack, home, log) if x11 else os.environ.copy()
        if pictures and app == "floem":
            env["FLOEM_FORCE_TINY_SKIA"] = "1"
        p = stack.enter_context(
            sp.Popen(argv, cwd=home, stdin=sp.PIPE, stdout=sp.PIPE, stderr=log, env=env)
        )
        stack.callback(p.kill)
        p.pointer = pointer.stdin
        p.reference = pictures
        try:
            if not shot(p, work, row, first, 0, "setup", cold=True):
                return
            if not shot(p, work, row, first, 1, "initial"):
                return
            # Without an explicit origin Sway repositions the first output
            # after the new one, changing the virtual pointer's bounding box.
            control(f"output {first} pos 0 0")
            control("create_output")
            sleep(0.25)
            control(f"output {second} mode 2016x1350 pos 1344 0 scale 1.5")
            layout = {
                o["name"]: o["rect"]["x"]
                for o in ipc("-t", "get_outputs")
                if o["active"]
            }
            if layout != {first: 0, second: 1344}:
                raise ValueError(layout)
            control(f"focus output {first}")
            control(f"move workspace to output {second}")
            control(f"focus output {second}")
            sleep(0.55)
            if not shot(p, work, row, second, 1, "idle"):
                return
            if not shot(p, work, row, second, 2, "changed"):
                return
            control(f"output {second} disable")
            sleep(0.55)
            if any(
                o["name"] == second and o["active"] for o in ipc("-t", "get_outputs")
            ):
                raise ValueError("still active")
            control("workspace number 1")
            sleep(0.15)
            if not shot(p, work, row, first, 2, "idle"):
                return
            if not shot(p, work, row, first, 1, "changed"):
                return
            p.stdin.close()
            p.wait(timeout=6)
        finally:
            row["exit"] = p.poll()


def main(release, out, names, scenes=None, x11=False):
    results = {}
    pictures = list(reference(scenes)) if scenes else None
    choices = [*smoke.CLIENTS, "quick"] if scenes else smoke.CLIENTS
    for name in names or choices:
        if name not in choices:
            raise ValueError(name)
        work = out / name
        work.mkdir()
        row = results[name] = {"states": []}
        try:
            trial(work, name, release, row, pictures, x11)
        except (sp.TimeoutExpired, BrokenPipeError) as exc:
            row["error"] = type(exc).__name__
        collect(work, row)
        print(
            name,
            row["exit"],
            [
                (s["percent"], f["matched"], f.get("pointer"))
                for s in row["states"]
                for f in s["frames"]
            ],
            flush=True,
        )
        (out / "results.json").write_text(
            json.dumps(results, separators=(",", ":")) + "\n"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--scenes", type=Path)
    parser.add_argument("--x11", action="store_true")
    main(**vars(parser.parse_args()))
