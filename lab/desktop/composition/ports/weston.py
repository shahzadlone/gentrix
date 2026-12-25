"""Run the same extracted desks directly on Wayland and behind a private Xwayland."""

import argparse
import json
import os
import platform
import re
import subprocess as sp
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Timer
from time import monotonic, sleep

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "effects/platforms"))
import smoke

SOCKET = "ports-gl"


@contextmanager
def service(argv, log, **env):
    with (
        log.open("wb") as stream,
        sp.Popen(argv, env={**os.environ, **env}, stdout=stream, stderr=stream) as proc,
    ):
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except sp.TimeoutExpired:
                    proc.kill()


def ready(proc, check):
    deadline = monotonic() + 8
    while not check():
        if proc.poll() is not None or monotonic() > deadline:
            raise RuntimeError(f"{proc.args[0]} did not start")
        sleep(0.04)


def protocol(log):
    # Only one desk (or one X server) on each new socket. Screenshooter
    # requests output capture, never an xdg_toplevel or a surface attachment.
    proof = {"toplevels": 0, "acknowledgements": 0, "buffer_commits": 0}
    xdg, buffers, pending = {}, {}, {}
    windows = set()
    with log.open(errors="replace") as lines:
        for line in lines:
            if match := re.search(
                r"get_xdg_surface\(new id xdg_surface#(\d+), wl_surface#(\d+)", line
            ):
                xdg[match[1]] = match[2]
            elif match := re.search(r"xdg_surface#(\d+)\.get_toplevel\(", line):
                windows.add(xdg[match[1]])
                proof["toplevels"] += 1
            elif match := re.search(r"xdg_surface#(\d+)\.ack_configure\(", line):
                if xdg[match[1]] in windows:
                    proof["acknowledgements"] += 1
            elif match := re.search(
                r"create_immed\(new id wl_buffer#(\d+), (\d+), (\d+)", line
            ):
                buffers[match[1]] = ["dma-buf", int(match[2]), int(match[3])]
            elif match := re.search(
                r"create_buffer\(new id wl_buffer#(\d+), \d+, (\d+), (\d+)", line
            ):
                buffers[match[1]] = ["shm", int(match[2]), int(match[3])]
            elif match := re.search(r"wl_surface#(\d+)\.attach\(wl_buffer#(\d+)", line):
                if match[1] in windows:
                    pending[match[1]] = buffers.get(match[2])
            elif (match := re.search(r"wl_surface#(\d+)\.commit\(\)", line)) and match[
                1
            ] in pending:
                proof["buffer_commits"] += 1
                proof["last_buffer"] = pending.pop(match[1])
    return proof


def capture(work, scale):
    sp.run(
        ["weston-screenshooter"],
        cwd=work,
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
        env={**os.environ, "WAYLAND_DISPLAY": SOCKET},
        timeout=4,
        check=True,
    )
    (path,) = work.glob("wayland-screenshot-*.png")
    with Image.open(path) as source:
        image = source.convert("RGB")
    path.unlink()
    if image.size != tuple(n * scale for n in smoke.SIZE):
        raise ValueError(f"wrong framebuffer geometry: {image.size}")
    return image if scale == 1 else image.resize(smoke.SIZE, Image.Resampling.BOX)


def exercise(name, release, work, x11, scale, result, images, double):
    argv = smoke.command(name, release, work / "profile", None)
    if name == "electron" and not x11:
        argv[argv.index("--ozone-platform=x11")] = "--ozone-platform=wayland"
    with (
        work.joinpath("desk.log").open("wb") as log,
        sp.Popen(argv, cwd=work, stdin=sp.PIPE, stdout=log, stderr=log) as proc,
        ExitStack() as stack,
    ):
        guard = Timer(40, proc.kill)  # Also bound blocked binary writes.
        guard.start()
        stack.callback(guard.cancel)
        stack.callback(proc.kill)
        if x11:
            x_capture, close = smoke.linux(proc)
            stack.callback(close)
        for i, (phase, split) in enumerate(smoke.CASES):
            packet = smoke.packet(i, split)
            proc.stdin.write(packet)
            proc.stdin.flush()
            if double:
                # A separate experiment, not a retry on failure: always expose
                # every state twice, allowing time for output scale events.
                sleep(0.25)
                proc.stdin.write(packet)
                proc.stdin.flush()
            del packet
            deadline = monotonic() + (6 if not i else 4)
            image = None
            while True:
                if proc.poll() is not None:
                    result["exit"] = proc.returncode
                    result["error"] = f"{phase}: early exit"
                    return
                if monotonic() >= deadline:
                    result["error"] = f"{phase}: no matching frame"
                    if image is not None:
                        result["last_rgb"] = [
                            image.getpixel(p)
                            for p in ((1315, 27), (234, 282), (784, 282), (1330, 282))
                        ]
                        image.save(work / "mismatch.png")
                    return
                sleep(0.045)
                if x11:
                    # Requires a mapped 1344×900 X window, focus, and matching
                    # pixels inside X before checking the final compositor.
                    frame = x_capture()
                    if frame is None or not smoke.visible(frame, i, split):
                        continue
                    if phase not in result["x_frames"]:
                        result["x_frames"].append(phase)
                image = capture(work, scale)
                if smoke.visible(image, i, split):
                    images[phase] = image
                    result["visible"].append(phase)
                    break
        proc.stdin.close()
        result["exit"] = proc.wait(timeout=6)


def run(name, release, work, double, x11=False, scale=1):
    work.mkdir()
    result = {"visible": [], "passed": False}
    images = {}
    session = "x11" if x11 else "wayland"
    os.environ.update(
        XDG_SESSION_TYPE=session,
        GDK_BACKEND=session,
        QT_QPA_PLATFORM="xcb" if x11 else session,
        RUNE_UNIX_BACKEND=session,
        HOME=str(work),
    )
    for key in ("DISPLAY", "WAYLAND_DISPLAY"):
        os.environ.pop(key, None)
    trace = work / "server.log"
    socket = Path(os.environ["XDG_RUNTIME_DIR"]) / SOCKET
    if socket.exists():
        raise RuntimeError("Weston socket already exists")
    with ExitStack() as stack:
        weston = stack.enter_context(
            service(
                [
                    "weston",
                    "-B",
                    "headless",
                    "--renderer=gl",
                    "--width=1344",
                    "--height=900",
                    f"--scale={scale}",
                    "--fake-seat",
                    "--no-config",
                    "--idle-time=0",
                    "--shell=kiosk-shell.so",
                    "--debug",
                    "-S",
                    SOCKET,
                ],
                trace,
                WAYLAND_DEBUG="server",
            )
        )
        ready(weston, socket.is_socket)
        if x11:
            os.environ["DISPLAY"] = display = os.environ["GENTRIX_PRIVATE_DISPLAY"]
            xserver = stack.enter_context(
                service(
                    [
                        "Xwayland",
                        display,
                        "-auth",
                        os.environ["XAUTHORITY"],
                        "-geometry",
                        "1344x900",
                        "-nolisten",
                        "tcp",
                        "-noreset",
                        "-glamor",
                        "gl",
                    ],
                    work / "xwayland.log",
                    WAYLAND_DISPLAY=SOCKET,
                )
            )
            ready(
                xserver,
                lambda: (
                    sp.run(
                        ["xdpyinfo"], stdout=sp.DEVNULL, stderr=sp.DEVNULL, check=False
                    ).returncode
                    == 0
                ),
            )
            result["x_frames"] = []
        else:
            os.environ["WAYLAND_DISPLAY"] = SOCKET
        try:
            exercise(name, release, work, x11, scale, result, images, double)
        except (sp.SubprocessError, OSError, RuntimeError) as exc:
            result["error"] = type(exc).__name__
    if "error" in result:
        text = (work / "desk.log").read_text(errors="replace")
        for message in (
            "enable the `winit/wayland` feature",
            "provided native window is not supported",
            "no display name and no $DISPLAY",
            "java.awt.HeadlessException",
        ):
            if message in text:
                result["diagnostic"] = message
                break
    result["weston"] = protocol(trace)
    result["passed"] = (
        len(images) == len(smoke.CASES)
        and result.get("exit") == 0
        and all(result["weston"].values())
    )
    return result, images


def changed(a, b):
    # Number of output pixels changing by >8 in at least one RGB channel.
    r, g, blue = ImageChops.difference(a, b).split()
    return sum(ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()[9:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--double", action="store_true")
    parser.add_argument("clients", nargs="*")
    args = parser.parse_intermixed_args()
    out, release = args.out, args.release
    clients = args.clients or smoke.CLIENTS
    if (
        sys.platform != "linux"
        or os.environ.get("XDG_RUNTIME_DIR") != str(out / "seat")
        or not set(clients) <= set(smoke.CLIENTS)
    ):
        sys.exit("Use run.sh with extracted matrix clients")
    data = {
        "system": platform.system(),
        "machine": platform.machine(),
        "weston": sp.check_output(["weston", "--version"], text=True).strip(),
        "xwayland": sp.check_output(
            ["Xwayland", "-version"], stderr=sp.STDOUT, text=True
        ).splitlines()[0],
        "phases": [phase for phase, _ in smoke.CASES],
        "clients": {},
    }
    for name in clients:
        row = data["clients"][name] = {}
        work = out / name
        work.mkdir()
        row["direct"], direct = run(name, release, work / "direct", args.double)
        row["hidpi"], _ = run(name, release, work / "hidpi", args.double, scale=2)
        row["xwayland"], compat = run(
            name, release, work / "xwayland", args.double, x11=True
        )
        row["changed_pixels"] = {
            phase: changed(image, compat[phase])
            for phase, image in direct.items()
            if phase in compat
        }
        print(name, row, flush=True)
    if args.double:
        data["second_write_ms"] = 250
    with (out / "results.json").open("x") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
