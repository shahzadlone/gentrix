"""Move a live desk between two headless Sway outputs. Run only via run.sh."""

import argparse
import io
import json
import os
import platform
import re
import shutil
import subprocess as sp
import sys
from contextlib import ExitStack
from pathlib import Path
from select import select
from threading import Timer
from time import monotonic, sleep

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "composition/ports"))
from weston import protocol, ready, service, smoke

ROUTES = ("direct", "hidpi", "compat")
STEPS = (
    ("start", 1, 1, 1),
    ("dense", 2, 2, 2),
    ("fractional", 2, 1.5, 1),
    ("return", 1, 1, 2),
)
DISPLAY = ":766"
SOCKET = "wayland-1"
SIZE = smoke.SIZE


def ipc(command):
    result = json.loads(sp.check_output(["swaymsg", "-r", command], timeout=3))
    if not all(r["success"] for r in result):
        raise RuntimeError("sway command failed")


def query(kind):
    return json.loads(sp.check_output(["swaymsg", "-rt", kind], timeout=3))


def windows(node):
    if node.get("pid"):
        yield node
    for child in node["nodes"] + node["floating_nodes"]:
        yield from windows(child)


def rect(node):
    return [node["rect"][field] for field in ("x", "y", "width", "height")]


def randr():
    text = sp.check_output(
        ["xrandr", "--current"],
        env={**os.environ, "DISPLAY": DISPLAY},
        stderr=sp.DEVNULL,
        text=True,
        timeout=3,
    )
    return list(map(int, re.search(r"current (\d+) x (\d+)", text).groups()))


def snapshot(output, scale):
    raw = sp.check_output(
        ["grim", "-o", output, "-s", str(scale), "-t", "ppm", "-"], timeout=4
    )
    with Image.open(io.BytesIO(raw)) as frame:
        if frame.size != tuple(int(d * scale) for d in SIZE):
            raise ValueError("framebuffer dimensions")
        frame.load()
        return frame


def classify(raw, index):
    split = smoke.CASES[index][1]
    logical = raw if raw.size == SIZE else raw.resize(SIZE, Image.Resampling.BOX)
    if smoke.visible(logical, index, split):
        return "fit", logical
    if raw.size != SIZE and smoke.visible(raw, index, split):
        return "1:1", logical
    return "miss", logical


def send(proc, index):
    remaining = memoryview(smoke.packet(index, smoke.CASES[index][1]))
    while remaining:
        remaining = remaining[proc.stdin.write(remaining) :]


def check_alive(proc):
    if proc.poll() is not None:
        raise ChildProcessError


def capture(proc, output, scale, index, budget=0):
    deadline = monotonic() + budget
    while True:
        check_alive(proc)
        state, image = classify(snapshot(output, scale), index)
        if state != "miss" or monotonic() >= deadline:
            return state, image
        sleep(0.08)


def pointer_ready(pointer):
    if (
        not select([pointer.stdout], [], [], 3)[0]
        or pointer.stdout.readline() != b"ready\n"
    ):
        raise RuntimeError("pointer unavailable")


def clicks(pointer, proc, x_origin, factor, split):
    # Opposite sides of the moving divider plus the far lower corner of the right pane.
    expected = [(224 + split - 12, 128), (224 + split + 12, 316), (1312, 480)]
    for x, y in expected:
        pointer.stdin.write(
            f"{x_origin + round(x / factor)} {round(y / factor)}\n".encode()
        )
        pointer.stdin.flush()
        pointer_ready(pointer)
    responses = []
    deadline = monotonic() + 0.16
    while select([proc.stdout], [], [], max(0, deadline - monotonic()))[0]:
        line = proc.stdout.readline()
        if not line:
            raise ChildProcessError
        if match := re.fullmatch(rb"click (\d+) (\d+)\s*", line):
            responses.append(list(map(int, match.groups())))
            if len(responses) == len(expected):
                break
    hit = len(responses) == len(expected) and all(
        abs(x - u) <= 2 and abs(y - v) <= 2
        for (x, y), (u, v) in zip(expected, responses)
    )
    return {"coordinates": responses, "hit": hit}


def trace_info(trace):
    info = protocol(trace)
    text = trace.read_text(errors="replace")
    info["preferred_120ths"] = [
        int(item)
        for item in re.findall(
            r"wp_fractional_scale_v1#\d+\.preferred_scale\((\d+)\)", text
        )
    ]
    info["output_enters"] = len(re.findall(r"wl_surface#\d+\.enter\(wl_output#", text))
    info["output_leaves"] = len(re.findall(r"wl_surface#\d+\.leave\(wl_output#", text))
    return info


def exercise(proc, pointer, work, trace, route, row):
    send(proc, 0)
    deadline = monotonic() + 6
    while True:
        check_alive(proc)
        views = list(windows(query("get_tree")))
        if views:
            break
        if monotonic() > deadline:
            raise TimeoutError("no view")
        sleep(0.05)
    (view,) = views
    ident = view["id"]
    row["structured"], image = capture(proc, "HEADLESS-1", 1, 0, 3)
    image.save(work / "structured.webp", lossless=True, method=0)
    previous = 0
    for label, output_num, scale, index in STEPS:
        item = row["steps"][label] = {}
        output = f"HEADLESS-{output_num}"
        if label == "fractional":
            ipc(f"output {output} mode 2016x1350 scale 1.5 position 1344 0")
        elif label != "start":
            ipc(
                f"[con_id={ident}] move container to output {output}; [con_id={ident}] focus"
            )
        if label != "start":
            sleep(0.26)
            item["retained"], image = capture(proc, output, scale, previous)
            if item["retained"] != "fit":
                image.save(work / f"{label}-retained.webp", lossless=True, method=0)
        check_alive(proc)
        (view,) = windows(query("get_tree"))
        (target,) = (o for o in query("get_outputs") if o["name"] == output)
        item["window"] = rect(view)
        item["focus"] = view["focused"]
        item["same_container"] = view["id"] == ident
        item["scale"] = target["scale"]
        item["mode"] = [target["current_mode"][k] for k in ("width", "height")]
        if (
            item["scale"] != scale
            or item["mode"] != [v * scale for v in SIZE]
            or rect(target) != [1344 * (output_num - 1), 0, *SIZE]
        ):
            raise RuntimeError("wrong output")
        if route != "direct":
            item["randr"] = randr()
        send(proc, index)
        sleep(0.12)
        item["paint"], image = capture(proc, output, scale, index, 0.55)
        item["buffer"] = protocol(trace).get("last_buffer")
        image.save(work / f"{label}.webp", lossless=True, method=0)
        split = smoke.CASES[index][1]
        item["pointer"] = clicks(pointer, proc, rect(target)[0], 1, split)
        if item["paint"] == "1:1":
            item["pixel_pointer"] = clicks(pointer, proc, rect(target)[0], scale, split)
        previous = index
    send(proc, 3)
    row["restored"], image = capture(proc, "HEADLESS-1", 1, 3, 1)
    image.save(work / "restored.webp", lossless=True, method=0)
    proc.stdin.close()
    row["exit"] = proc.wait(timeout=5)


def run(name, route, release, out):
    work = out / name / route
    work.mkdir(parents=True)
    trace = work / "trace.log"
    row = {"steps": {}}
    x11 = route != "direct"
    seat = out / "seat"
    socket = seat / SOCKET
    with ExitStack() as stack:
        if socket.exists():
            raise RuntimeError("stale compositor socket")
        sway = stack.enter_context(
            service(["sway", "-c", out / "sway.conf"], work / "sway.log")
        )
        ipc_socket = seat / f"sway-ipc.{os.getuid()}.{sway.pid}.sock"
        ready(sway, lambda: ipc_socket.is_socket() and socket.is_socket())
        os.environ.update(SWAYSOCK=str(ipc_socket), WAYLAND_DISPLAY=SOCKET)
        stack.callback(os.environ.pop, "SWAYSOCK")
        stack.callback(os.environ.pop, "WAYLAND_DISPLAY")
        ipc("focus output HEADLESS-1")
        pointer = stack.enter_context(
            sp.Popen([out / "pointer"], stdin=sp.PIPE, stdout=sp.PIPE)
        )
        stack.callback(pointer.terminate)
        pointer_ready(pointer)
        if x11:
            if Path("/tmp/.X11-unix/X766").exists() or Path("/tmp/.X766-lock").exists():
                raise RuntimeError("display occupied")
            server = stack.enter_context(
                service(
                    [
                        "Xwayland",
                        DISPLAY,
                        "-auth",
                        os.environ["XAUTHORITY"],
                        "-geometry",
                        "1344x900",
                        "-nolisten",
                        "tcp",
                        "-noreset",
                        "-glamor",
                        "gl",
                        *(["-hidpi"] if route == "hidpi" else []),
                    ],
                    trace,
                    WAYLAND_DEBUG="client",
                )
            )
            ready(
                server,
                lambda: (
                    sp.run(
                        ["xdpyinfo", "-display", DISPLAY],
                        check=False,
                        stdout=sp.DEVNULL,
                        stderr=sp.DEVNULL,
                    ).returncode
                    == 0
                ),
            )
        argv = smoke.command(name, release, work / "profile", None)
        if name == "electron" and not x11:
            argv[argv.index("--ozone-platform=x11")] = "--ozone-platform=wayland"
        session = "x11" if x11 else "wayland"
        env = dict(
            os.environ,
            XDG_SESSION_TYPE=session,
            GDK_BACKEND=session,
            QT_QPA_PLATFORM="xcb" if x11 else session,
            RUNE_UNIX_BACKEND=session,
            HOME=str(work),
        )
        env.pop("SWAYSOCK")
        if x11:
            env.pop("WAYLAND_DISPLAY")
            env["DISPLAY"] = DISPLAY
        else:
            env["WAYLAND_DEBUG"] = "client"
        logpath = work / "desk.log" if x11 else trace
        log = stack.enter_context(logpath.open("wb"))
        proc = stack.enter_context(
            sp.Popen(
                argv,
                cwd=work,
                env=env,
                stdin=sp.PIPE,
                stdout=sp.PIPE,
                stderr=log,
                bufsize=0,
            )
        )
        guard = Timer(26, proc.kill)
        guard.start()
        stack.callback(guard.cancel)
        stack.callback(proc.kill)
        try:
            exercise(proc, pointer, work, trace, route, row)
        except (OSError, sp.SubprocessError, RuntimeError, ValueError) as exc:
            row["error"] = type(exc).__name__
            row["exit"] = proc.poll()
            text = logpath.read_text(errors="replace")
            for diagnostic in (
                "enable the `winit/wayland` feature",
                "provided native window is not supported",
                "no display name and no $DISPLAY",
                "java.awt.HeadlessException",
            ):
                if diagnostic in text:
                    row["diagnostic"] = diagnostic
                    break
        row["trace"] = trace_info(trace)
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("release", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("clients", nargs="*")
    args = p.parse_args()
    clients = args.clients or smoke.CLIENTS
    if (
        sys.platform != "linux"
        or os.environ.get("XDG_RUNTIME_DIR") != str(args.out / "seat")
        or os.getenv("WLR_BACKENDS") != "headless"
        or not set(clients) <= set(smoke.CLIENTS)
    ):
        sys.exit("Use run.sh")
    data = {
        "host": [platform.system(), platform.machine()],
        "local_tools": {
            tool: bool(shutil.which(tool))
            for tool in (
                "xcrun",
                "powershell.exe",
                "wine",
                "wine64",
                "qemu-system-x86_64",
                "qemu-system-aarch64",
                "VBoxManage",
                "vmrun",
            )
        },
        "sway": sp.check_output(["sway", "--version"], text=True).strip(),
        "xwayland": sp.check_output(
            ["Xwayland", "-version"], stderr=sp.STDOUT, text=True
        ).splitlines()[0],
        "clients": {},
    }
    for name in clients:
        data["clients"][name] = {}
        for route in ROUTES:
            row = data["clients"][name][route] = run(
                name, route, args.release, args.out
            )
            print(
                name,
                route,
                row.get("diagnostic", row.get("error", row.get("exit"))),
                row.get("structured"),
                [
                    (v.get("retained"), v.get("paint"), v.get("pointer", {}).get("hit"))
                    for v in row["steps"].values()
                ],
                row.get("restored"),
                flush=True,
            )
            (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
