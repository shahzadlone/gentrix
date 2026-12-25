"""Measure exposure and key delivery independently on a private X server."""

import argparse
import json
import os
import signal
import sys
import traceback
from contextlib import closing, contextmanager
from pathlib import Path
from select import select
from subprocess import SubprocessError, check_output
from time import monotonic, sleep

from PIL import Image, ImageDraw, ImageFont
from Xlib import XK, X
from Xlib.error import XError
from Xlib.ext import composite, xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "composition/pacing"))
from measure_pacing import (
    CLIENTS,
    Host,
    Surface,
    command,
    encode,
    fields,
    process,
    stable,
)


def ms(start):
    return round((monotonic() - start) * 1000, 2)


def witness(drawable):
    # One X read for the draft and terminal in the same screen region.
    # XRGB's padding byte need not agree between the root and a GL buffer.
    data = bytearray(drawable.get_image(235, 445, 290, 135, X.ZPixmap, 0xFFFFFFFF).data)
    data[3::4] = bytes(len(data) // 4)
    return data[: 290 * 50 * 4], data[290 * 100 * 4 :]


def press(screen, letter):
    code = screen.conn.keysym_to_keycode(XK.string_to_keysym(letter))
    xtest.fake_input(screen.conn, X.KeyPress, code)
    xtest.fake_input(screen.conn, X.KeyRelease, code)
    screen.conn.sync()


@contextmanager
def stalled(proc):
    # Stop only the main release process (the reader of the lab protocol).
    proc.send_signal(signal.SIGSTOP)
    try:
        _, status = os.waitpid(proc.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        yield
    finally:
        proc.send_signal(signal.SIGCONT)


def cover(screen):
    window = screen.root.create_window(
        0,
        0,
        1344,
        900,
        0,
        24,
        X.InputOutput,
        X.CopyFromParent,
        background_pixel=0x0B1512,
        override_redirect=1,
        event_mask=X.KeyPressMask,
    )
    tile = Image.new("RGB", (480, 144), "#0b1512")
    pen = ImageDraw.Draw(tile)
    font = check_output(["fc-match", "DejaVu Sans", "-f", "%{file}"], text=True)
    pen.rounded_rectangle((0, 0, 479, 143), 20, fill="#10261e", outline="#254e3a")
    pen.arc((30, 48, 60, 83), 180, 360, "#5bec9c", 4)
    pen.rounded_rectangle((24, 64, 66, 94), 6, fill="#5bec9c")
    pen.text(
        (95, 42),
        "Switching workspaces",
        font=ImageFont.truetype(font, 23),
        fill="#ebfbf2",
    )
    pen.text(
        (96, 81),
        "Waiting for the new view before typing",
        font=ImageFont.truetype(font, 15),
        fill="#a2c7b5",
    )
    return window, tile.tobytes("raw", "BGRX")


def backing(window):
    # Reacquire the current backing after swaps: an old named pixmap can
    # remain valid while no longer describing the visible client.
    pixmap = window.composite_name_window_pixmap()
    try:
        return witness(pixmap)
    finally:
        pixmap.free()


def exercise(host, mask, tile, rows, mode, shot):
    screen = host.screen
    main = screen.root

    def draw(active):
        model = fields(
            rows,
            187 if active else 68,
            "Ridge · unsent" if active else "Review · ready",
            560,
        )
        model[1] = "Laptop   /   Ridgeline" if active else "Studio   /   Review"
        return model

    def calibrate(active):
        host.paint(draw(active), (b"", b""))
        root = stable(screen, lambda _: witness(main))
        assert backing(host.window) == root
        return root

    new = calibrate(False)
    old = calibrate(True)
    assert old[0] != new[0] and old[1] != new[1]
    guarded = mode == "fenced"
    if shot and not guarded:
        screen.capture(shot / "before.webp")
    with stalled(host.proc):
        start = monotonic()
        if mode != "client":
            mask.map()
            mask.configure(stack_mode=X.Above)
            if guarded:
                mask.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
            gc = mask.create_gc()
            for offset in (0, 72):
                start_byte = offset * 480 * 4
                mask.put_image(
                    gc,
                    432,
                    280 + offset,
                    480,
                    72,
                    X.ZPixmap,
                    24,
                    0,
                    tile[start_byte : start_byte + 72 * 480 * 4],
                )
            gc.free()
            screen.conn.sync()
        host.pulse = not host.pulse
        packet = encode([str(int(host.pulse)), *draw(False)])
        assert len(packet) < 4096 and os.write(host.proc.stdin.fileno(), packet) == len(
            packet
        )
        focus_at_key = host.owns_focus()
        press(screen, "k")
        during = witness(main)
        first = ms(start)
        if shot and guarded:
            screen.capture(shot / "veil.webp")
        sleep(max(0, 0.12 - (monotonic() - start)))
        end = witness(main)
        observed = ms(start)
    # First matching pair under the cover, not simply the new header.
    deadline = monotonic() + 1.5
    while backing(host.window) != new:
        if monotonic() > deadline:
            raise TimeoutError("hidden pair")
        sleep(0.003)
    ready = ms(start)
    if mode != "client":
        mask.unmap()
        screen.conn.sync()
        host.focus()
    released = witness(main) == new
    # A new real key acts as a FIFO sentinel. Record both echoes, not timing
    # alone. The test never forwards them to a PTY or agent.
    press(screen, "v")
    replies = []
    deadline = monotonic() + 1.5
    while "v" not in replies:
        if not select([host.proc.stdout], [], [], max(0, deadline - monotonic()))[0]:
            raise TimeoutError("fresh key")
        chunk = os.read(host.proc.stdout.fileno(), 1024)
        if not chunk:
            raise RuntimeError("lost client")
        replies.extend(chunk.decode().splitlines())
    sink = []
    while screen.conn.pending_events():
        event = screen.conn.next_event()
        if event.type == X.KeyPress and event.window == mask:
            sink.append(event.detail)
    stable(screen, lambda _: witness(main) == new)
    if shot and guarded:
        screen.capture(shot / "review.webp")
    background = bytes((0x12, 0x15, 0x0B))

    def neutral(frame):
        return all(
            all(
                part[channel::4] == bytes([value]) * (len(part) // 4)
                for channel, value in enumerate(background)
            )
            for part in frame
        )

    return {
        "ms": [first, observed, ready],
        "old": [during == old, end == old],
        "neutral": [neutral(during), neutral(end)],
        "keyboard_owner": focus_at_key,
        "echo": replies,
        "sink": len(sink),
        "first_reveal": released,
    }


def trial(name, release, screen, out, log, record):
    with process(command(name, release), log) as native:
        host = Host(screen, native)
        rows = [""] * 13
        host.paint(fields(rows, 0, "", 560), (b"", b""))
        window = host.window
        window.composite_redirect_window(composite.RedirectAutomatic)
        screen.conn.sync()
        mask, tile = cover(screen)
        try:
            modes = ["client", "visual", "fenced"]
            index = CLIENTS.index(name) % 3
            for mode in modes[index:] + modes[:index]:
                record["stage"] = mode
                record[mode] = exercise(
                    host, mask, tile, rows, mode, out if name == "qt" else None
                )
        finally:
            mask.destroy()
            window.composite_unredirect_window(composite.RedirectAutomatic)
            screen.conn.sync()
    record["stage"] = "done"


def run(args):
    screen = Surface()
    screen.conn.composite_query_version()
    result = {"clients": {}, "seat": os.environ["GENTRIX_BACKEND"]}
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.clients or CLIENTS:
            row = result["clients"][name] = {"stage": "open"}
            try:
                trial(name, args.release, screen, args.out, log, row)
            except (
                AssertionError,
                RuntimeError,
                ValueError,
                OSError,
                SubprocessError,
                XError,
            ) as e:
                row["error"] = type(e).__name__
                traceback.print_exc(file=log)
            print(
                name,
                row["stage"],
                [row.get(m, {}).get("echo") for m in ("client", "visual", "fenced")],
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(result, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.getenv("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise SystemExit("use composition/live/run.sh --veil")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=Path)
    p.add_argument("clients", nargs="*")
    options = p.parse_args()
    if set(options.clients) - set(CLIENTS):
        p.error("unknown desk")
    run(options)
