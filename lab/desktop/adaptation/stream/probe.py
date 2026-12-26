"""Exercise release windows under non-ASCII paths, split UTF-8 and opaque pixel payloads.

Linux: composition/live/run.sh MATRIX EMPTY_OUTPUT --stream [clients ...].
Native Windows/macOS: use effects/platforms/stage.py, then run this file with
OUTPUT_DIR RELEASE_ROOT --isolated-desktop --fonts regular.ttf bold.ttf mono.ttf
on a disposable unlocked desktop as described by effects/platforms/smoke.py.
"""

import argparse
import json
import os
import platform
import subprocess as sp
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from threading import Timer
from time import monotonic, sleep

from PIL import Image, ImageChops

LAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LAB / "effects/platforms"))
import smoke

LABELS = ("resume", "résumé", "re\u0301sume\u0301", "東", "西", "🟡", "🟢")
PAIRS = ((0, 1), (1, 2), (3, 4), (5, 6))


def label_packet(text, pulse):
    text = "Review   /   " + text
    return smoke.encode(
        [
            str(int(pulse)),
            "560",
            text,
            "Ready",
            "Design",
            "Review",
            "Build",
            "Team",
            text,
            *[""] * 10,
            "Browser",
            *[""] * 10,
            "Terminal",
            *[""] * 14,
        ]
    )


def snapshot(grab, accept, timeout=2):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        frame = grab()
        if frame is not None and accept(frame):
            return frame
        sleep(0.008)
    raise TimeoutError("changed pixels unavailable")


def title(frame):
    return frame.crop((228, 4, 716, 55)).convert("RGB")


def delta(a, b):
    r, g, blue = ImageChops.difference(a, b).split()
    changed = ImageChops.lighter(ImageChops.lighter(r, g), blue)
    return changed.width * changed.height - changed.histogram()[0]


def test(proc, grab, row, folder):
    pulse = False

    def put(data):
        proc.stdin.write(data)
        proc.stdin.flush()

    def ready(im):
        rgb = smoke.MINT if pulse else smoke.BLUE
        return all(abs(a - b) <= 6 for a, b in zip(im.getpixel((1315, 27)), rgb))

    def settle(data, first=False):
        put(data)
        snapshot(grab, ready, 25 if first else 3)
        sleep(0.04)
        return title(snapshot(grab, ready))

    def show(text, first=False):
        nonlocal pulse
        pulse = not pulse
        return settle(label_packet(text, pulse), first)

    refs = []
    for n, text in enumerate(LABELS):
        row["phase"] = "whole " + str(n)
        ref = show(text, not n)
        low, high = ref.getextrema()[1]
        assert high - low > 65, "no label ink"
        refs.append(ref)
    row["differences"] = [delta(refs[x], refs[y]) for x, y in PAIRS]
    long = "Ridgeline / Review the full workspace before deploying to Studio"
    tests = [
        (long + "  #17", long + "  #24"),
        ("#17  " + long, "#24  " + long),
        ("#17  " + LABELS[3], "#24  " + LABELS[4]),
        ("#17  " + LABELS[5], "#24  " + LABELS[6]),
    ]
    extra = []
    row["identity"] = []
    for a, b in tests:
        row["phase"] = "identity " + str(len(row["identity"]))
        first, second = show(a), show(b)
        extra.extend((first, second))
        row["identity"].append(delta(first, second))
    strip = Image.new("RGB", (488, (len(refs) + len(extra)) * 51))
    for i, im in enumerate(refs + extra):
        strip.paste(im, (0, 51 * i))
    strip.save(folder / "labels.webp", lossless=True)
    for n in range(1, len(LABELS)):
        row["phase"] = "split " + str(n)
        prior = show(LABELS[0])
        data = label_packet(LABELS[n], not pulse)
        # Split after the first byte of a two-, three- or four-byte codepoint.
        offset = next(i for i, b in enumerate(data) if b >= 128) + 1
        put(data[:offset])
        sleep(0.04)
        old = grab()
        held = old is not None and ready(old) and title(old) == prior
        pulse = not pulse
        actual = settle(data[offset:])
        row["splits"].append([n, offset, held, delta(actual, refs[n])])
    # One out-of-band CRT sentinel is also placed inside each visible pane.
    row["phase"] = "binary"
    data = bytearray(smoke.packet(1, 448))
    header = data.index(10) + 1
    boundary = header + 448 * 448 * 4
    for start, width in [(header, 448), (boundary, 672)]:
        pixel = start + 4 * (width * 100 + 100)
        data[pixel : pixel + 4] = b"\r\n\x1a\xff"
    assert pulse
    previous = grab()
    start = 0
    for end in (header + 1, boundary, boundary + 3, len(data) - 1):
        put(memoryview(data)[start:end])
        start = end
        sleep(0.040)
        old = grab()
        row["binary"].append(
            [
                end,
                old is not None
                and ready(old)
                and old.crop((224, 60, 1344, 508))
                == previous.crop((224, 60, 1344, 508)),
            ]
        )
    put(data[-1:])
    image = snapshot(grab, lambda im: smoke.visible(im, 1, 448))
    row["sentinels"] = [list(image.getpixel((x, 160))[:3]) for x in (324, 772)]
    row["phase"] = "text again"
    pulse = False
    final = show(LABELS[1])
    row["final"] = delta(refs[1], final)
    row["phase"] = "complete"


def run(name, args, row, log):
    folder = args.out / ("Café · 東京 " + name)
    folder.mkdir()
    argv = smoke.command(name, args.release, folder / "profile", args.fonts)
    with (
        sp.Popen(
            argv, cwd=folder, stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=log
        ) as proc,
        ExitStack() as stack,
    ):
        guard = Timer(52, proc.kill)
        guard.start()
        stack.callback(guard.cancel)
        try:
            if sys.platform == "linux":
                grab, close = smoke.linux(proc)
                stack.callback(close)
            elif sys.platform == "darwin":
                grab = smoke.macos(proc.pid, folder)
            else:
                grab = smoke.windows(proc.pid)
            test(proc, grab, row, folder)
            proc.stdin.close()
            row["exit"] = proc.wait(timeout=8)
        finally:
            if proc.poll() is None:
                proc.kill()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("release", type=lambda v: Path(v).resolve(strict=True))
    p.add_argument("names", nargs="*")
    p.add_argument("--fonts", nargs=3, type=lambda v: Path(v).resolve(strict=True))
    p.add_argument("--isolated-desktop", action="store_true")
    args = p.parse_args()
    if not __debug__ or not set(args.names) <= set(smoke.CLIENTS):
        p.error("unknown clients or assertions disabled")
    if sys.platform == "linux":
        if (
            os.getenv("DISPLAY") not in (":754", ":755", ":842")
            or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
        ):
            p.error("use composition/live/run.sh --stream")
    elif sys.platform not in ("darwin", "win32") or not args.isolated_desktop:
        p.error("dedicated desktop required")
    else:
        args.out = args.out.resolve()
        args.out.mkdir()
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
    result = {"system": platform.system(), "arch": platform.machine(), "clients": {}}
    with (args.out / "private.log").open("w") as log:
        for name in args.names or smoke.CLIENTS:
            r = result["clients"][name] = {
                "phase": "launch",
                "splits": [],
                "binary": [],
            }
            try:
                run(name, args, r, log)
            except (
                AssertionError,
                OSError,
                RuntimeError,
                ValueError,
                sp.SubprocessError,
            ) as exc:
                r["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(
                name, r["phase"], r.get("differences"), r.get("sentinels"), flush=True
            )
            (args.out / "results.json").write_text(
                json.dumps(result, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    main()
