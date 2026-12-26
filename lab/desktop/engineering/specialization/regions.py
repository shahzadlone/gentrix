"""Paired replay: full host, Rust bridge, or a direct layer reader. No timing includes raster."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from probe import HOSTS, Host, Surface, command, process, wait_for, clock, ms, resources

SIZE = (1344, 900)
DIMS = (488, 32)
ORIGINS = [(280, 360), (820, 360)]


def sequence(folder):
    font = ImageFont.truetype("DejaVuSansMono.ttf", 14)
    with Image.open(folder / "source.png") as pic:
        base = pic.convert("RGBA")
    assert base.size == SIZE
    yield 0, base, base
    for i in range(24):
        slot = i % 2
        tile = Image.new("RGBA", DIMS, "#15211e")
        draw = ImageDraw.Draw(tile)
        draw.text(
            (21, 7),
            ("lab $ git status    " if not slot else "build  /  linked    ")
            + str(i + 1),
            font=font,
            fill="#dbede3",
        )
        draw.rectangle((366, 13, 370 + 4 * i, 17), fill="#3ce487")
        # Distinct in-band witness, including compared with the other pane.
        draw.rectangle((2, 2, 13, 29), fill=(30 + i * 8, 206 - i * 7, 80 + i * 6))
        base = base.copy()
        base.paste(tile, ORIGINS[slot])
        yield 1 + slot, base, tile
    with Image.open(folder / "lotus-return.png") as pic:
        reset = pic.convert("RGBA")
    yield 0, reset, reset


@contextmanager
def route(mode, proc, build, log):
    if mode != "relay":
        yield proc.stdin, None
        return
    with sp.Popen(
        [build / "relay"], stdin=sp.PIPE, stdout=proc.stdin, stderr=log
    ) as bridge:
        try:
            yield bridge.stdin, bridge
        finally:
            bridge.stdin.close()
            assert bridge.wait(timeout=3) == 0


def inspect(screen, slot, frame):
    actual = screen.grab(0, 0, *SIZE)
    delta = ImageChops.difference(frame.convert("RGB"), actual)
    # Check the changed and the unchanged pane separately. A good average can hide a stale line.
    max_error = max(
        max(ImageStat.Stat(delta.crop((x, y, x + DIMS[0], y + DIMS[1]))).mean)
        for x, y in ORIGINS
    )
    max_error = max(max_error, max(ImageStat.Stat(delta).mean))
    assert max_error <= 1.5, (slot, max_error)
    return round(max_error, 5)


def draw(writer, screen, record, partial, host=None, *, preceding=None):
    slot, base, whole, part = record
    point = ORIGINS[slot - 1] if slot else ORIGINS[0]
    x, y = point[0] + 6, point[1] + 12
    expect = base.getpixel((x, y))[:3]

    def seen():
        actual = screen.grab(x, y, 1, 1).getpixel((0, 0))
        return all(abs(a - b) <= 2 for a, b in zip(actual, expect))

    if host is None:
        assert not seen(), ("ambiguous witness", slot, expect)
    start = monotonic()
    if preceding:
        writer.write(preceding[3 if partial else 2])
    writer.write(part if partial else whole)
    writer.flush()
    submitted = ms(start)
    if host:
        wait_for(host.locate, "window", 20)
    # The standard window-discovery interval can obscure the entire tile cost.
    while not seen():
        if monotonic() - start > 5:
            raise TimeoutError("region")
        sleep(0.00025)
    elapsed = ms(start)
    return [submitted, elapsed, inspect(screen, slot, base)]


def measure(screen, name, release, build, frames, modes, log):
    row = []
    direct = "direct" in modes
    with process(command(name, build / "release" if direct else release), log) as proc:
        host = Host(screen, proc)
        for idx, mode in enumerate(modes):
            partial = mode in ("direct", "relay")
            with route(mode, proc, build, log) as (writer, bridge):
                draw(writer, screen, frames[0], partial, None if idx else host)
                host.focus()
                assert host.owns_focus()
                t = clock(proc.pid)
                bridge_cpu = clock(bridge.pid) if bridge else 0
                timings = [draw(writer, screen, r, partial) for r in frames[1:-1]]
                cpu_ms = round(1000 * (clock(proc.pid) - t))
                bridge_ms = (
                    round(1000 * (clock(bridge.pid) - bridge_cpu)) if bridge else 0
                )
                # An input decoder that keeps just the newest packet can appear
                # correct for serial updates but silently drop the left-hand strip.
                paired = [
                    draw(writer, screen, frames[j + 1], partial, preceding=frames[j])
                    for j in range(1, len(frames) - 1, 2)
                ]
                # Full reset must evict both old layers, not only hide their markers.
                reset = draw(writer, screen, frames[-1], partial)
                row.append(
                    dict(
                        mode=mode,
                        timings=timings,
                        paired=paired,
                        reset=reset,
                        cpu_ms=cpu_ms,
                        bridge_ms=bridge_ms,
                        pss=resources(proc.pid)["pss_mib"],
                    )
                )
    return row


def main(out, release, build, folder, *names):
    if (
        not __debug__
        or os.environ["DISPLAY"] != ":754"
        or os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]
    ):
        raise RuntimeError("private stage required")
    frames = [
        (slot, base, base.tobytes(), bytes([slot]) + part.tobytes())
        for slot, base, part in sequence(folder)
    ]
    screen = Surface()
    results = {}
    with (out / "private.log").open("w") as log:
        for i, name in enumerate(names or HOSTS):
            assert name in HOSTS
            if name == "floem":
                os.environ["FLOEM_FORCE_TINY_SKIA"] = "1"
            else:
                os.environ.pop("FLOEM_FORCE_TINY_SKIA", None)
            order = ["full", "relay"]
            if i % 2:
                order.reverse()
            scores = measure(
                screen, name, release, build, frames, order + order[::-1], log
            )
            if name in ("egui", "gpui", "qt", "quick"):
                # Same patched binary reads both formats, with a header for either.
                control = [
                    (slot, base, b"\x00" + whole, part)
                    for slot, base, whole, part in frames
                ]
                order = (
                    ["patched", "direct"]
                    if name in ("egui", "qt")
                    else ["direct", "patched"]
                )
                scores += measure(
                    screen, name, release, build, control, order + order[::-1], log
                )
            results[name] = scores
            print(name, len(scores), "blocks", flush=True)
            (out / "results.json").write_text(
                json.dumps(results, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:5]), *sys.argv[5:])
