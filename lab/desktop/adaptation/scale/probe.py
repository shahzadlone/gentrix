"""Run with run.sh. Publish only the distilled record from collect.py."""

import argparse
import io
import json
import os
import subprocess as sp
import sys
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
from time import monotonic, sleep

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "effects/platforms"))
import smoke

ROUTES = {"live": [100, 125, 150, 100], "cold": [125], "hold": [100] * 4}
QUIET = {"up": [100, 125, 150, 100], "down": [100, 150, 125, 100]}


def ipc(*args):
    return json.loads(sp.check_output(["swaymsg", "-r", *args], timeout=4))


def mode(percent):
    w, h = (n * percent // 100 for n in smoke.SIZE)
    return f"output HEADLESS-1 mode {w}x{h} scale {percent / 100}"


def output(percent):
    (out,) = ipc("-t", "get_outputs")
    size = [out["current_mode"][k] for k in ("width", "height")]
    logical = [out["rect"][k] for k in ("width", "height")]
    if (
        out["name"] != "HEADLESS-1"
        or out["scale"] != percent / 100
        or tuple(logical) != smoke.SIZE
        or size != [n * percent // 100 for n in logical]
    ):
        raise RuntimeError("unexpected output geometry")
    return {"percent": percent, "mode": size, "logical": logical}


@contextmanager
def compositor(work, percent):
    with TemporaryDirectory(dir=os.environ["TMPDIR"]) as home, ExitStack() as stack:
        root = Path(home)
        conf = root / "sway.conf"
        conf.write_text(
            "xwayland disable\nswaybg_command -\ndefault_border none\n"
            "default_floating_border none\nfocus_follows_mouse no\nmouse_warping none\n"
            + mode(percent)
            + "\n"
        )
        os.environ.update(HOME=home, XDG_RUNTIME_DIR=home)
        os.environ.pop("WAYLAND_DISPLAY", None)
        os.environ.pop("SWAYSOCK", None)
        trace = stack.enter_context((work / "server.log").open("wb"))
        sway = stack.enter_context(
            sp.Popen(
                ["sway", "-c", conf],
                cwd=root,
                stdout=trace,
                stderr=trace,
                env={**os.environ, "WAYLAND_DEBUG": "server"},
            )
        )
        stack.callback(sway.terminate)
        deadline = monotonic() + 6
        while True:
            wayland = next((p for p in root.glob("wayland-*") if p.is_socket()), None)
            ipc_socket = next(
                (p for p in root.glob("sway-ipc.*.sock") if p.is_socket()), None
            )
            if wayland and ipc_socket:
                break
            if sway.poll() is not None or monotonic() > deadline:
                raise RuntimeError("private Sway not ready")
            sleep(0.035)
        os.environ.update(SWAYSOCK=str(ipc_socket), WAYLAND_DISPLAY=wayland.name)
        output(percent)
        yield root


def capture(state):
    raw = sp.check_output(
        [
            "grim",
            "-o",
            "HEADLESS-1",
            "-s",
            str(state["percent"] / 100),
            "-t",
            "ppm",
            "-",
        ],
        timeout=4,
    )
    with Image.open(io.BytesIO(raw)) as image:
        if list(image.size) != state["mode"]:
            raise RuntimeError("capture geometry mismatch")
        image.load()
        return image


def sample(proc, state, work, step, index, settle=False):
    phase, split = smoke.CASES[index]
    if settle:
        phase = "settled"
        sleep(0.4)
    else:
        proc.stdin.write(smoke.packet(index, split))
        proc.stdin.flush()
    deadline = monotonic() + (4 if not (step or index) else 0.95)
    while True:
        sleep(0.060)
        if proc.poll() is not None:
            return False
        image = capture(state)
        logical = (
            image
            if image.size == smoke.SIZE
            else image.resize(smoke.SIZE, Image.Resampling.BOX)
        )
        matched = smoke.visible(logical, index, split)
        if settle or matched or monotonic() >= deadline:
            break
    frame = {
        "phase": phase,
        "matched": matched,
        "offset": (work / "server.log").stat().st_size,
    }
    if not matched:
        frame["pulse_left_right"] = [
            logical.getpixel(pos) for pos in ((1315, 27), (234, 282), (1330, 282))
        ]
    if index in (1, 2):
        counts = {rgb: n for n, rgb in image.getcolors(65536)}
        frame["exact_pane_pixels"] = [
            counts.get(color, 0) for color in (smoke.LEFT, smoke.RIGHT)
        ]
    image.save(work / f"{step}-{phase}.png", compress_level=1)
    state["frames"].append(frame)
    return True


def trial(name, release, work, scales, quiet):
    work.mkdir()
    row = {"states": []}
    with compositor(work, scales[0]) as home, ExitStack() as stack:
        argv = smoke.command(name, release, home / "profile", None)
        if name == "electron":
            argv[argv.index("--ozone-platform=x11")] = "--ozone-platform=wayland"
        log = stack.enter_context((work / "app.log").open("wb"))
        proc = stack.enter_context(
            sp.Popen(argv, stdin=sp.PIPE, stdout=log, stderr=log, cwd=home)
        )
        stack.callback(proc.kill)
        guard = Timer(45, proc.kill)
        guard.start()
        stack.callback(guard.cancel)
        try:
            for step, percent in enumerate(scales):
                if step:
                    if scales[step - 1] != percent and not all(
                        op["success"] for op in ipc(mode(percent))
                    ):
                        raise RuntimeError("output change failed")
                    sleep(0.25)
                state = {**output(percent), "frames": []}
                row["states"].append(state)
                if quiet and step:
                    # No application write since the preceding scale. Check the existing
                    # split first, then demand a visibly different one on the first update.
                    previous = 1 if step % 2 else 2
                    if not sample(proc, state, work, step, previous, settle=True):
                        row["early"] = True
                        return row
                    indices = (3 - previous,)
                else:
                    indices = (0, 1) if quiet else range(len(smoke.CASES))
                for index in indices:
                    if not sample(proc, state, work, step, index):
                        row["early"] = True
                        return row
                    if (
                        len(scales) == 1
                        and index == 0
                        and not sample(proc, state, work, step, index, settle=True)
                    ):
                        row["early"] = True
                        return row
            proc.stdin.close()
            proc.wait(timeout=5)
        except BrokenPipeError:
            row["early"] = True
            # Discard any buffered bytes before Popen's context closes stdin.
            with suppress(BrokenPipeError):
                proc.stdin.close()
            proc.wait(timeout=5)
        except sp.TimeoutExpired as exc:
            if exc.cmd != argv:
                raise
            row["eof_timeout"] = True
        finally:
            row["exit"] = proc.poll()
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("clients", nargs="*")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    names = args.clients or smoke.CLIENTS
    if (
        not set(names) <= set(smoke.CLIENTS)
        or os.environ.get("WLR_BACKENDS") != "headless"
        or not os.environ["HOME"].startswith("/tmp/gx-scale.")
        or "DISPLAY" in os.environ
    ):
        parser.error("use run.sh with extracted matrix releases")
    data = {
        "sway": sp.check_output(["sway", "--version"], text=True).strip(),
        "routes": QUIET if args.quiet else ROUTES,
        "phases": [phase for phase, _ in smoke.CASES],
        "clients": {},
    }
    for name in names:
        rows = data["clients"][name] = {}
        for route, scales in data["routes"].items():
            row = rows[route] = trial(
                name, args.release, args.out / f"{name}-{route}", scales, args.quiet
            )
            print(
                name,
                route,
                row["exit"],
                [sum(f["matched"] for f in s["frames"]) for s in row["states"]],
                flush=True,
            )
            (args.out / "checkpoints.json").write_text(
                json.dumps(data, indent=2) + "\n"
            )


if __name__ == "__main__":
    main()
