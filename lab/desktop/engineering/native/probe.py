"""Replay Gentrix frames on an isolated CI desktop. Publish counts, never screen content."""

import argparse
import json
import os
import platform
from queue import Empty, Queue
import subprocess as sp
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread, Timer
from time import monotonic, sleep

from contextlib import contextmanager
import socket
from build import CLIENTS, FITTED, CONTROL, HERE, WIN, MAC, build
from fit import COMPACT
from paired import paired_readback
from focus import observe
from update import installs
from PIL import Image, ImageChops, ImageStat

FRAMES = (
    "source",
    "inbox",
    "resize",
    "park",
    "recover",
    "lotus-theme",
    "files",
    "changes",
    "map",
    "verified",
)
SIZE = COMPACT if FITTED else (1344, 900)


def mac(pid, out, result):
    import Quartz as q

    result["capture"] = bool(q.CGPreflightScreenCaptureAccess())
    result["input"] = bool(q.CGPreflightPostEventAccess())

    def capture():
        for w in q.CGWindowListCopyWindowInfo(
            q.kCGWindowListOptionOnScreenOnly, q.kCGNullWindowID
        ):
            if w[q.kCGWindowOwnerPID] != pid or w[q.kCGWindowLayer] != 0:
                continue
            b = w[q.kCGWindowBounds]
            if b["Width"] < 600 or b["Height"] < 400:
                continue
            result["window"] = [int(b["Width"]), int(b["Height"])]
            if not result["capture"]:
                return None
            path = out / "surface.png"
            sp.run(
                [
                    "/usr/sbin/screencapture",
                    "-x",
                    "-o",
                    "-l",
                    str(w[q.kCGWindowNumber]),
                    path,
                ],
                check=True,
                timeout=4,
            )
            with Image.open(path) as f:
                return f.convert("RGB")

    def key():
        if not result["input"]:
            return
        from AppKit import NSRunningApplication, NSApplicationActivateIgnoringOtherApps

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app:
            app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
            until = monotonic() + 1
            while not app.isActive() and monotonic() < until:
                sleep(0.025)
            result["foreground"] = bool(app.isActive())
        for down in [True, False]:
            q.CGEventPostToPid(
                pid, q.CGEventCreateKeyboardEvent(None, 0x64, down)
            )  # F8

    return capture, key


def windows(pid, out, result):
    import ctypes as c
    from ctypes import wintypes as w
    import winimage

    u = c.WinDLL("user32", use_last_error=True)
    u.SetProcessDPIAware()
    u.GetForegroundWindow.restype = w.HWND
    u.GetWindowThreadProcessId.argtypes = (w.HWND, c.POINTER(w.DWORD))
    u.GetClientRect.argtypes = (w.HWND, c.POINTER(w.RECT))
    u.IsWindowVisible.argtypes = (w.HWND,)
    u.PostMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    enum = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u.EnumWindows.argtypes = (enum, w.LPARAM)

    def own(hwnd):
        person, area = w.DWORD(), w.RECT()
        u.GetWindowThreadProcessId(hwnd, c.byref(person))
        if (
            person.value != pid
            or not u.IsWindowVisible(hwnd)
            or not u.GetClientRect(hwnd, c.byref(area))
        ):
            return False
        if area.right < 600 or area.bottom < 400:
            return False
        result["window"] = [area.right, area.bottom]
        return True

    def capture():
        handles = []

        def visit(hwnd, _):
            if own(hwnd):
                handles.append(hwnd)
            return True

        u.EnumWindows(enum(visit), 0)
        if handles:
            result["foreground"] = u.GetForegroundWindow() in handles
            if FITTED and not paired_readback():
                from PIL import ImageGrab

                result["display"] = [u.GetSystemMetrics(0), u.GetSystemMetrics(1)]
                return ImageGrab.grab(window=handles[-1]).convert("RGB")
            return winimage.capture(handles[-1], result)

    def key():
        hwnd = u.GetForegroundWindow()
        if hwnd and own(hwnd):
            # Focus can be a child control, notably AWT's keyboard proxy.
            class ThreadInfo(c.Structure):
                _fields_ = [
                    ("cbSize", w.DWORD),
                    ("flags", w.DWORD),
                    *(
                        (n, w.HWND)
                        for n in ("active", "focus", "capture", "menu", "move", "caret")
                    ),
                    ("rect", w.RECT),
                ]

            info = ThreadInfo(cbSize=c.sizeof(ThreadInfo))
            if u.GetGUIThreadInfo(0, c.byref(info)) and info.focus:
                focused_pid = w.DWORD()
                u.GetWindowThreadProcessId(info.focus, c.byref(focused_pid))
                if focused_pid.value == pid:
                    hwnd = info.focus
            result["input"] = bool(
                u.PostMessageW(hwnd, 0x100, 0x77, 0x420001)
                and u.PostMessageW(hwnd, 0x101, 0x77, 0xC0420001)
            )

    return capture, key


def sample(proc, out, r, start, views, frames, events, connection):
    replies = Queue()

    def read():
        for line in events:
            if line.strip() == b"f8":
                replies.put("f8")

    reader = Thread(target=read, daemon=True)
    reader.start()
    capture, key = (mac if MAC else windows)(proc.pid, out, r)
    r.update(sent=0, visible=0, errors=[], f8=0)
    for i, name in enumerate(views):
        with Image.open(
            start if not i else HERE.parent / "workspace/images" / (name + ".webp")
        ) as f:
            expected = f.convert("RGB").resize(SIZE)
        # A plausible but stale adjacent frame must not satisfy the image threshold.
        pulse = (235, 43, 170) if i % 2 else (32, 206, 124)
        expected.paste(pulse, (76, 58, 100, 82))
        frames.write(expected.convert("RGBA").tobytes())
        frames.flush()
        r["sent"] += 1
        deadline = monotonic() + (15 if not i else 3)
        while True:
            if proc.poll() is not None:
                raise ChildProcessError(proc.returncode)
            frame = capture()
            if frame is not None:
                # Ignore the frame, menu bar or shadow, never the workspace itself.
                w, h = r["window"]
                scale = max(1, round(frame.width / w))
                if (
                    abs(w - SIZE[0]) <= 48
                    and abs(h - SIZE[1]) <= 96
                    and frame.width >= scale * SIZE[0]
                    and frame.height >= scale * SIZE[1]
                ):
                    left = (frame.width - scale * SIZE[0]) // 2
                    bottom = frame.height - left
                    frame = frame.crop(
                        (left, bottom - scale * SIZE[1], left + scale * SIZE[0], bottom)
                    )
                frame = frame.resize(SIZE, Image.Resampling.BOX)
                err = max(ImageStat.Stat(ImageChops.difference(frame, expected)).mean)
                if (
                    err < 2.0
                    and max(abs(a - b) for a, b in zip(frame.getpixel((88, 70)), pulse))
                    < 12
                ):
                    if WIN and (not FITTED or paired_readback()):
                        r.setdefault("matched_overlap", []).append(r.get("overlap_mae"))
                    r["errors"].append(round(err, 3))
                    r["visible"] += 1
                    break
                r["last_miss"] = round(err, 3)
            if monotonic() > deadline or (
                r.get("window") and r.get("capture") is False
            ):
                break
            sleep(0.08)
        if not i and r.get("window"):
            key()
            try:
                r["access"] = observe(proc.pid)
            except (ImportError, OSError, ValueError, sp.TimeoutExpired) as exc:
                r["access"] = {"error": type(exc).__name__}
            if r.get("input"):
                try:
                    replies.get(timeout=2)
                    r["f8"] = 1
                except Empty:
                    pass
        if r["visible"] != r["sent"]:
            break
    frames.close()
    if connection is not None:
        connection.shutdown(socket.SHUT_WR)
    r["exit"] = proc.wait(timeout=8)
    reader.join(timeout=1)
    if reader.is_alive():
        raise TimeoutError("input reader")
    r["f8"] += replies.qsize()


@contextmanager
def channel(command, out, loopback):
    options = dict(cwd=out, stderr=sp.PIPE)
    if not loopback:
        with sp.Popen(command, stdin=sp.PIPE, stdout=sp.PIPE, **options) as proc:
            yield proc, proc.stdin, proc.stdout, None
        return
    with socket.create_server(("127.0.0.1", 0), backlog=1) as server:
        server.settimeout(20)
        env = {**os.environ, "GENTRIX_TRIAL_PORT": str(server.getsockname()[1])}
        with sp.Popen(
            command, stdin=sp.DEVNULL, stdout=sp.DEVNULL, env=env, **options
        ) as proc:
            try:
                connection, _ = server.accept()
            except OSError:
                proc.kill()
                raise
            with (
                connection,
                connection.makefile("wb") as frames,
                connection.makefile("rb") as events,
            ):
                yield proc, frames, events, connection


def launch(command, out, data, start, views):
    data["stage"] = "launch"
    loopback = CONTROL and Path(command[-1]).name == "main.cjs"
    with channel(command, out, loopback) as (proc, frames, events, connection):
        diagnostics = []

        def drain():
            for line in proc.stderr:
                text = line.decode(errors="replace").lower()
                for phrase in (
                    "library not loaded",
                    "failed to create",
                    "glfw error",
                    "pixel format",
                    "error creating",
                    "opengl",
                    "gpu process",
                    "stdin",
                    "stdio",
                    "console",
                    "pipe",
                    "not supported",
                    "fatal",
                    "access denied",
                    "panic",
                    "no available adapter",
                    "module not found",
                    "no module named",
                    "unsupported",
                    "cannot open display",
                    "qt platform plugin",
                    "not found",
                ):
                    if phrase in text and phrase not in diagnostics:
                        diagnostics.append(phrase)

        worker = Thread(target=drain, daemon=True)
        worker.start()
        guard = Timer(75, proc.kill)
        guard.start()
        try:
            sample(proc, out, data, start, views, frames, events, connection)
            data["stage"] = (
                "pixels"
                if data["visible"] != len(views)
                else "input"
                if data["f8"] != 1
                else "exit"
                if data["exit"]
                else "pass"
            )
        finally:
            guard.cancel()
            try:
                data["exit"] = proc.wait(timeout=2)
            except sp.TimeoutExpired:
                proc.kill()
                data["exit"] = proc.wait(timeout=5)
            worker.join(timeout=1)
            if diagnostics:
                data["diagnosis"] = diagnostics


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("client", choices=CLIENTS)
    args = p.parse_args()
    if (
        os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.getenv("GITHUB_ACTIONS") != "true"
        or not (WIN or MAC)
    ):
        p.error("dedicated hosted Windows or macOS session required")
    r = dict(
        system=platform.system(),
        arch=platform.machine(),
        client=args.client,
        stage="build",
        size=SIZE,
    )
    try:
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            out = Path(folder).resolve()
            command = build(args.client, out)
            if CONTROL:
                r["variant"] = {"imgui": "SDL3 software", "electron": "loopback"}[
                    args.client
                ]
            if (
                WIN
                and FITTED
                and not CONTROL
                and args.client in ("imgui", "vizia", "egui")
            ):
                sp.run(
                    [
                        r"C:\msys64\usr\bin\bash.exe",
                        "-lc",
                        "pacman -S --noconfirm --needed mingw-w64-ucrt-x86_64-mesa",
                    ],
                    check=True,
                )
                r["mesa"] = True
            r["stage"] = "install"
            r["windows"] = []
            for index, (installed, start) in enumerate(
                installs(args.client, command, out, r)
            ):
                window = {}
                r["windows"].append(window)
                try:
                    launch(
                        installed,
                        out,
                        window,
                        start,
                        FRAMES if not index else FRAMES[:2],
                    )
                except (
                    ChildProcessError,
                    BrokenPipeError,
                    sp.TimeoutExpired,
                    OSError,
                ) as exc:
                    window["error"] = type(exc).__name__
            r["stage"] = next(
                (w["stage"] for w in r["windows"] if w["stage"] != "pass"), "pass"
            )
    except (
        OSError,
        sp.SubprocessError,
        TimeoutError,
        ImportError,
        StopIteration,
        ValueError,
    ) as exc:
        r["error"] = type(exc).__name__
        if isinstance(exc, sp.CalledProcessError):
            r["code"] = exc.returncode
        print(exc, file=sys.stderr)
    finally:
        print(
            "::notice title=Gentrix native::" + json.dumps(r, separators=(",", ":")),
            flush=True,
        )
    return int(r["stage"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
